#!/usr/bin/env python3
"""Assemble single-package Stable evidence from inspected SDK target records."""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

try:
    from .openwrt_targets import entries
except ImportError:
    from openwrt_targets import entries

ROOT=Path(__file__).resolve().parents[1]
IDENTITY=('openwrtVersion','target','subtarget','packageArch','rustTarget','pkgtype')
ZIG_IDENTITY=('openwrtVersion','target','subtarget','packageArch','pkgtype')


def assemble(records,package_commit,run_id,run_attempt,local=False):
    expected={tuple(str(row[key]) for key in IDENTITY) for row in entries()}
    selected=[record for record in records if record.get('channel')=='stable']
    identities=[tuple(str(row.get(key,'')) for key in IDENTITY) for row in selected]
    if set(identities)!=expected or len(identities)!=len(expected):
        raise ValueError('stable: missing, duplicate or unexpected SDK target record')
    build=selected[0]['build'];upstream=selected[0]['upstream'];package=selected[0]['package']
    for record in selected:
        if any(record[key]!=value for key,value in [('build',build),('upstream',upstream),('package',package)]):
            raise ValueError('stable: inconsistent source/package/build identity')
    rows=[{key:value for key,value in row.items() if key not in {'channel','build','upstream','package','schemaVersion'}} for row in selected]
    if len(records)!=len(expected):raise ValueError('extra channel or target evidence')
    result={'schemaVersion':4,'packageCommit':package_commit,'runId':run_id,'runAttempt':run_attempt,
            'package':{key:value for key,value in package.items() if key not in {'upstream','build','targets','qualificationState'}},
            'upstream':upstream,'build':build,'targets':rows,
            'qualificationState':'automated-qualification',
            'releaseEligible':True}
    if local:
        result.update(qualificationState='local-package-qualification',releaseEligible=False)
        result['localRunId']=str(run_id);result['runId']=None;result['runAttempt']=None
    return result


def assemble_zig(records,package_commit,run_id,run_attempt,local=False):
    """Assemble schema 5 evidence for the Zig build profiles.

    A Zig record carries Zig/engine provenance that the Rust profile expresses
    through rustc/cargo. The matrix is whatever the records cover; a partial
    matrix can never be release eligible.
    """
    profiles={record.get('buildProfile') for record in records}
    if len(profiles)!=1 or None in profiles:
        raise ValueError('zig: mixed or missing build profiles')
    profile=profiles.pop()
    selected=[record for record in records if record.get('channel')=='stable']
    identities=[tuple(str(row.get(key,'')) for key in ZIG_IDENTITY) for row in selected]
    registry={tuple(str(row[key]) for key in ZIG_IDENTITY) for row in entries()}
    declared=set(identities)
    if len(declared)!=len(identities):
        raise ValueError('zig: duplicate target record')
    if not declared<=registry:
        raise ValueError('zig: target record outside the registry')
    build=selected[0]['build'];upstream=selected[0]['upstream'];package=selected[0]['package']
    for record in selected:
        if any(record[key]!=value for key,value in [('build',build),('upstream',upstream),('package',package)]):
            raise ValueError('zig: inconsistent source/package/build identity')
        reproducibility=record.get('reproducibility',{})
        if not reproducibility.get('checked') and (not local and declared==registry):
            raise ValueError('zig: release evidence requires a byte-identical payload rebuild')
    rows=[{key:value for key,value in row.items() if key not in {'channel','build','upstream','package','schemaVersion','buildProfile'}} for row in selected]
    full=declared==registry
    package_identity={key:value for key,value in package.items() if key not in {'upstream','build','targets','qualificationState'}}
    package_identity['payloadSource']=build.get('payloadSource')
    result={'schemaVersion':5,'buildProfile':profile,'packageCommit':package_commit,
            'runId':run_id,'runAttempt':run_attempt,
            'package':package_identity,
            'upstream':upstream,
            'matrix':{'registry':'metadata/openwrt-targets.json','scope':'full' if full else 'poc',
                      'targets':[{key:row[key] for key in ZIG_IDENTITY} for row in rows]},
            'build':build,'targets':rows,
            'qualificationState':'automated-qualification' if (full and not local) else 'profile-poc',
            'releaseEligible':bool(full and not local)}
    if local:
        result['localRunId']=str(run_id);result['runId']=None;result['runAttempt']=None
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--records',type=Path,required=True)
    parser.add_argument('--package-commit',required=True)
    parser.add_argument('--run-id',required=True)
    parser.add_argument('--run-attempt',type=int,required=True)
    parser.add_argument('--local',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--artifacts-dir',type=Path)
    parser.add_argument('--apk',default='apk')
    parser.add_argument('--sign-private-key',type=Path)
    parser.add_argument('--sign-public-key',type=Path)
    parser.add_argument('--sign-tool')
    parser.add_argument('--key-source',default='external')
    args=parser.parse_args()
    files=sorted(args.records.rglob('target-qualification-*.json'))
    records=[json.loads(path.read_text()) for path in files]
    profiles={record.get('buildProfile') for record in records}
    if profiles and profiles!={None}:
        result,verify_args=zig_evidence(args,records,parser)
    else:
        result=assemble(records,args.package_commit,args.run_id if args.local else int(args.run_id),args.run_attempt,args.local)
        if not args.local:
            if not args.artifacts_dir:
                parser.error('published qualification requires --artifacts-dir for actual byte verification')
            try:
                from .verify_qualification import verify
            except ImportError:
                from verify_qualification import verify
            expected=argparse.Namespace(channel='stable',package_commit=args.package_commit,
                version=None,release=None,upstream_repository=None,upstream_tag=None,upstream_commit=None,
                openwrt_version=None,package_arch=None,pkgtype=None,artifacts_dir=args.artifacts_dir,apk=args.apk)
            errors=verify(result,expected)
            if errors:raise ValueError('; '.join(errors))
    descriptor,name=tempfile.mkstemp(prefix='.qualification-',dir=args.output.parent)
    try:
        with os.fdopen(descriptor,'w') as stream:
            stream.write(json.dumps(result,indent=2)+'\n');stream.flush();os.fsync(stream.fileno())
        os.replace(name,args.output)
    finally:
        Path(name).unlink(missing_ok=True)


def zig_evidence(args,records,parser):
    """Sign and verify schema 5 evidence; Zig evidence is never left unsigned."""
    try:
        from .qualification_attestation import LOCAL_KEY_SOURCE,sign,verify as verify_attestation
        from .verify_qualification import verify
    except ImportError:
        from qualification_attestation import LOCAL_KEY_SOURCE,sign,verify as verify_attestation
        from verify_qualification import verify
    if not args.sign_private_key or not args.sign_public_key:
        parser.error('Zig profile evidence must be signed (--sign-private-key/--sign-public-key)')
    result=assemble_zig(records,args.package_commit,args.run_id if args.local else int(args.run_id),args.run_attempt,args.local)
    result['attestation']=sign(result,args.sign_private_key,args.sign_public_key,args.sign_tool,args.key_source)
    local_key=result['attestation'].get('keySource')==LOCAL_KEY_SOURCE
    expected=argparse.Namespace(channel='stable',package_commit=args.package_commit,
        version=None,release=None,upstream_repository=None,upstream_tag=None,upstream_commit=None,
        openwrt_version=None,package_arch=None,pkgtype=None,
        artifacts_dir=args.artifacts_dir,apk=args.apk,
        allow_profile_poc=result['releaseEligible'] is not True,allow_local_key=local_key)
    errors=verify(result,expected)
    if errors:raise ValueError('; '.join(errors))
    return result,expected


if __name__=='__main__':main()
