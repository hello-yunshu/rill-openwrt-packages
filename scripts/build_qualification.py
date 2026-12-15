#!/usr/bin/env python3
"""Assemble qualification evidence from inspected SDK target records.

Two products come out of this file and they must not be mixed up:

* ``assemble`` builds the Stable Rust Runtime manifest (schema 4). It is the
  only artifact that can feed a release (release.yml, build_feed_manifest.py).
* ``assemble_zig`` builds experimental Zig probe evidence (schema 5). It is
  always ``releaseEligible=false`` and no formal consumer reads it.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

try:
    from .openwrt_targets import entries
    from .zig_probe_profile import PROBE_QUALIFICATION_STATE, REGISTRY_PATH, WORKFLOW_PATH
except ImportError:
    from openwrt_targets import entries
    from zig_probe_profile import PROBE_QUALIFICATION_STATE, REGISTRY_PATH, WORKFLOW_PATH

ROOT=Path(__file__).resolve().parents[1]
IDENTITY=('openwrtVersion','target','subtarget','packageArch','rustTarget','pkgtype')
ZIG_IDENTITY=('openwrtVersion','target','subtarget','packageArch','pkgtype')
# Per-target build detail that is expected to differ between rows.
ZIG_TARGET_BUILD=('reproducibility', 'inputs')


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


def _common_build(records):
    """Return the build identity shared by every probe record.

    Only per-target detail (rebuild results and inputs whose sysroot or rendered
    recipe belongs to one SDK) may differ; everything that claims compiler,
    features or committed inputs must agree.
    """
    def reduction(record):
        build=record['build']
        inputs={key:value for key,value in build.get('inputs',{}).items()
                if key not in ('sysroot','renderedRecipeSha256')}
        return {**{key:value for key,value in build.items() if key not in ZIG_TARGET_BUILD}, 'inputs':inputs,
                'payloadSource':build.get('payloadSource')}
    first=reduction(records[0])
    for record in records[1:]:
        if reduction(record)!=first:
            raise ValueError('zig: inconsistent build identity between target records')
    if first.get('wasmEngine') not in (None, {}):
        raise ValueError('zig: the WASM engine profile is not qualified and cannot be assembled')
    return first


def assemble_zig(records,package_commit,run_id,run_attempt,local=False):
    """Assemble experimental Zig probe evidence (schema 5, never releasable)."""
    if not records:
        raise ValueError('zig: no target records')
    profiles={record.get('buildProfile') for record in records}
    if profiles!={'zig'}:
        raise ValueError('zig: only the experimental zig probe profile can be assembled')
    for record in records:
        if record.get('packageCommit')!=package_commit:
            raise ValueError('zig: target record belongs to a different commit')
    selected=[record for record in records if record.get('channel')=='experimental']
    if len(selected)!=len(records):
        raise ValueError('zig: probe records must carry the experimental channel')
    identities=[tuple(str(row.get(key,'')) for key in ZIG_IDENTITY) for row in selected]
    registry={tuple(str(row[key]) for key in ZIG_IDENTITY) for row in entries()}
    declared=set(identities)
    if len(declared)!=len(identities):
        raise ValueError('zig: duplicate target record')
    if not declared<=registry:
        raise ValueError('zig: target record outside the registry')
    package=selected[0]['package']
    formal=selected[0].get('formalRuntime')
    for record in selected:
        if record['package']!=package:
            raise ValueError('zig: inconsistent probe package identity')
        if record.get('formalRuntime')!=formal:
            raise ValueError('zig: inconsistent formal Runtime pin identity')
        reproducibility=record.get('reproducibility',{})
        if not reproducibility.get('checked') or reproducibility.get('runs')!=2 or reproducibility.get('byteIdentical') is not True:
            raise ValueError('zig: every target needs two byte-identical independent rebuilds')
        if reproducibility.get('shippedBinarySha256')!=record.get('binarySha256') or reproducibility.get('rebuiltBinarySha256')!=record.get('binarySha256'):
            raise ValueError('zig: rebuild digests are not bound to the packaged binary')
    build=_common_build(selected)
    rows=[]
    for record in selected:
        row={key:value for key,value in record.items() if key not in
             {'channel','build','package','formalRuntime','schemaVersion','buildProfile','packageCommit','workflow'}}
        # The rendered recipe and the SDK sysroot belong to one row's SDK, so
        # they are carried per target instead of in the shared build identity.
        row['renderedRecipeSha256']=record['build'].get('inputs',{}).get('renderedRecipeSha256')
        rows.append(row)
    full=declared==registry
    package_identity={key:value for key,value in package.items()}
    package_identity['payloadSource']=build.get('payloadSource')
    result={'schemaVersion':5,'evidenceKind':'zig-probe','buildProfile':'zig',
            'packageCommit':package_commit,'runId':run_id,'runAttempt':run_attempt,
            'run':{'workflow':WORKFLOW_PATH,'registry':REGISTRY_PATH,'profile':'zig',
                   'commit':package_commit,'runId':run_id,'runAttempt':run_attempt},
            'package':package_identity,
            'formalRuntime':formal,
            'matrix':{'registry':REGISTRY_PATH,'scope':'full' if full else 'poc',
                      'targets':[{key:row[key] for key in ZIG_IDENTITY} for row in rows]},
            'build':build,'targets':rows,
            'qualificationState':PROBE_QUALIFICATION_STATE,
            'releaseEligible':False}
    if local:
        result['localRunId']=str(run_id);result['runId']=None;result['runAttempt']=None
        result['run']['runId']=None
        result['run']['runAttempt']=None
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
    parser.add_argument('--key-source',default='local-test')
    parser.add_argument('--checkout',type=Path)
    parser.add_argument('--require-full-matrix',action='store_true')
    parser.add_argument('--require-rebuild',action='store_true')
    parser.add_argument('--require-execution',action='store_true')
    parser.add_argument('--trust-store',type=Path)
    parser.add_argument('--allow-local-test-key',action='store_true')
    args=parser.parse_args()
    if args.checkout:
        head=subprocess.check_output(['git','-C',str(args.checkout),'rev-parse','HEAD'],text=True).strip()
        if head!=args.package_commit:
            parser.error('--package-commit differs from the checked out candidate')
    files=sorted(args.records.rglob('target-qualification-*.json'))
    records=[json.loads(path.read_text()) for path in files]
    profiles={record.get('buildProfile') for record in records}
    if profiles and profiles!={None}:
        result=zig_evidence(args,records,parser)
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
    """Sign and verify schema 5 evidence; probe evidence is never left unsigned."""
    try:
        from .qualification_attestation import LOCAL_KEY_SOURCE,sign
        from .verify_qualification import verify
    except ImportError:
        from qualification_attestation import LOCAL_KEY_SOURCE,sign
        from verify_qualification import verify
    if not args.sign_private_key or not args.sign_public_key:
        parser.error('Zig probe evidence must be signed (--sign-private-key/--sign-public-key)')
    if args.key_source not in (LOCAL_KEY_SOURCE, 'external'):
        parser.error('--key-source must be local-test or external')
    result=assemble_zig(records,args.package_commit,args.run_id if args.local else int(args.run_id),args.run_attempt,args.local)
    result['attestation']=sign(result,args.sign_private_key,args.sign_public_key,args.sign_tool,args.key_source)
    if args.local:
        # Local research evidence has no run identity and is never verified as
        # a gate; CI always assembles with a real runId/runAttempt.
        return result
    expected=argparse.Namespace(channel='stable',package_commit=args.package_commit,
        version=None,release=None,upstream_repository=None,upstream_tag=None,upstream_commit=None,
        openwrt_version=None,package_arch=None,pkgtype=None,
        artifacts_dir=args.artifacts_dir,apk=args.apk,
        allow_local_test_key=args.allow_local_test_key and result['attestation'].get('keySource')==LOCAL_KEY_SOURCE,
        require_full_matrix=args.require_full_matrix,
        require_rebuild=args.require_rebuild,
        require_execution=args.require_execution,
        trust_store=args.trust_store,checkout_head=args.package_commit)
    errors=verify(result,expected)
    if errors:raise ValueError('; '.join(errors))
    return result


if __name__=='__main__':main()
