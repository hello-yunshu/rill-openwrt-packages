#!/usr/bin/env python3
"""Inspect an SDK package and record its real source/feature/compiler inputs."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from inspect_runtime_package import inspect
from openwrt_targets import entries
from build_toolchain import version
from verify_sdk_feeds import inspect as inspect_feeds
from source_patch_identity import inspect as inspect_patches
from verify_source_inputs import verify as verify_source

ROOT=Path(__file__).resolve().parents[1]


def shipped_runtime_lock(lock_text, packages):
    """Return the Cargo.lock subset reachable from the shipped Runtime feature graph.

    Optional workspace members (for example the polars analytics crate) remain
    in the workspace lock but are not compiled into rill-runtime. Auditing that
    full lock would report their advisories as shipped Runtime findings. This
    closure keeps every dependency referenced by the actual cargo tree, including
    target-specific records needed to parse the lock, and excludes the rest.
    """
    records={}
    for block in re.split(r'(?m)^\[\[package\]\]\n',lock_text)[1:]:
        match=re.match(r'name = "([^"]+)"\nversion = "([^"]+)"',block)
        if not match:raise ValueError('invalid Cargo.lock package record')
        dependencies=[]
        listed=re.search(r'(?m)^dependencies = \[\n(.*?)\n\]',block,re.S)
        if listed:
            for line in listed.group(1).splitlines():
                entry=re.match(r'\s*"([^"]+)"',line)
                if entry:dependencies.append(entry.group(1))
        records[(match.group(1),match.group(2))]=(block,dependencies)
    keep=set(packages)
    def resolve(spec):
        fields=spec.split()
        return [(name,version) for (name,version) in records if name==fields[0] and (len(fields)==1 or version==fields[1])]
    changed=True
    while changed:
        changed=False
        for key in list(keep):
            if key not in records:raise ValueError('shipped Runtime dependency is missing from Cargo.lock: '+str(key))
            for dependency in records[key][1]:
                for target in resolve(dependency):
                    if target not in keep:
                        keep.add(target);changed=True
    return 'version = 3\n\n'+''.join('[[package]]\n'+records[key][0] for key in sorted(keep))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package',type=Path,required=True)
    parser.add_argument('--channel',choices=['stable','preview'],required=True)
    parser.add_argument('--openwrt-version',required=True)
    parser.add_argument('--architecture',required=True)
    parser.add_argument('--pkgtype',choices=['ipk','apk'],required=True)
    parser.add_argument('--source-dir',type=Path,required=True)
    parser.add_argument('--sdk-dir',type=Path,required=True)
    parser.add_argument('--sdk-archive-sha256',required=True)
    parser.add_argument('--config-log',type=Path,required=True)
    parser.add_argument('--source-cache',type=Path,default=Path(os.environ.get('RUNNER_TEMP',tempfile.gettempdir()))/'rill-qualified-source.git')
    parser.add_argument('--apk',default='apk')
    parser.add_argument('--cargo-audit',default='cargo-audit')
    parser.add_argument('--audit-db',type=Path,default=Path(tempfile.gettempdir())/'rill-rustsec-db')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--profile',choices=['rust','zig','zig+wasmtime'],default='rust')
    parser.add_argument('--zig',default='zig')
    parser.add_argument('--zig-target')
    parser.add_argument('--payload-dir',type=Path)
    parser.add_argument('--payload-entry',default='runtime_probe.zig')
    parser.add_argument('--zig-arg',action='append',default=[])
    parser.add_argument('--optimize',default='ReleaseSmall')
    parser.add_argument('--link-mode',choices=['dynamic-musl','static'],default='dynamic-musl')
    parser.add_argument('--engine-source',choices=['cargo-build','prebuilt-release'])
    parser.add_argument('--engine-version')
    parser.add_argument('--engine-asset-url')
    parser.add_argument('--engine-asset-sha256')
    parser.add_argument('--engine-lock',type=Path)
    parser.add_argument('--engine-audit-json',type=Path)
    parser.add_argument('--engine-rust-toolchain')
    parser.add_argument('--engine-pulley',action='store_true')
    parser.add_argument('--skip-rebuild',action='store_true')
    parser.add_argument('--allow-missing-feeds',action='store_true')
    args=parser.parse_args()
    if args.profile!='rust':
        try:
            from .collect_zig_qualification import collect
        except ImportError:
            from collect_zig_qualification import collect
        collect(args);return
    targets=[row for row in entries() if row['openwrtVersion']==args.openwrt_version and row['packageArch']==args.architecture and row['pkgtype']==args.pkgtype]
    if len(targets)!=1:raise ValueError('SDK target must resolve uniquely from registry')
    target=targets[0]
    filename='rill-runtime' if args.channel=='stable' else 'rill-runtime-preview'
    metadata=json.loads((ROOT/'metadata'/(filename+'.json')).read_text())
    package={**metadata['package'],'recipe':metadata['package']['canonicalRecipe']};upstream=dict(metadata['upstream'])
    if upstream.get('repository')!='https://github.com/hello-yunshu/rill-ml':raise ValueError('noncanonical upstream repository')
    upstream['repository']='hello-yunshu/rill-ml'
    if args.channel=='preview':package['channel']=metadata['channel']
    actual=inspect(args.package,package['name'],args.architecture,f"{package['version']}-r{package['release']}",args.apk)
    compiler=subprocess.check_output(['rustc','--version'],text=True).strip()
    if compiler.split()[1]!=version():raise ValueError('actual compiler differs from reviewed toolchain')
    cargo_env={**os.environ,'CARGO_HOME':str(args.sdk_dir/'dl/cargo')}
    tree=subprocess.check_output(['cargo','tree','--locked','--edges','normal,build','-p','rill-runtime','--target',target['rustTarget'],'--prefix','none','--format','{p}|{f}'],cwd=args.source_dir,text=True,env=cargo_env)
    graph_packages=set()
    for line in tree.splitlines():
        package_record=line.removesuffix(' (*)').split('|',1)[0].strip()
        fields=package_record.split()
        if len(fields)>=2 and fields[1].startswith('v'):
            graph_packages.add((fields[0],fields[1][1:]))
    if not graph_packages:raise ValueError('shipped Runtime package graph is empty')
    if any(name in {'polars','zstd','zstd-safe','zstd-sys'} for name,_ in graph_packages):
        raise ValueError('optional analytics dependency leaked into the shipped Runtime feature graph')
    engine={line.removesuffix(' (*)') for line in tree.splitlines() if line.startswith('wasmtime v')}
    if len(engine)!=1:raise ValueError('expected one resolved WASM engine')
    engine_name,features=engine.pop().split('|');features=set(features.split(','))
    if not {'component-model','runtime','pulley','cranelift'}<=features or 'component-model-async' in features:
        raise ValueError('default runtime WASM security boundary changed')
    patches=inspect_patches(ROOT,metadata,args.source_dir)
    source_identity=verify_source(ROOT,metadata,args.source_dir,args.source_cache)
    inventory=json.loads(subprocess.check_output(['cargo','metadata','--locked','--no-deps','--format-version','1'],cwd=args.source_dir,text=True,env=cargo_env))
    versions=[item['version'] for item in inventory['packages'] if item['name']=='rill-runtime']
    if versions!=[package['version']]:raise ValueError('actual source Runtime version differs from package metadata')
    lock=args.source_dir/'Cargo.lock'
    lock_digest=hashlib.sha256(lock.read_bytes()).hexdigest()
    audit_env={key:value for key,value in cargo_env.items() if key!='CARGO_NET_OFFLINE'}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    filtered_lock=args.output.with_name('security-audit-'+args.output.stem+'-shipped-runtime.lock')
    filtered_lock.write_text(shipped_runtime_lock(lock.read_text(),graph_packages))
    def run_audit(target,stem):
        command=[args.cargo_audit,'audit','--db',str(args.audit_db),'--file',str(target),'--json']
        try:
            completed=subprocess.run(command,text=True,capture_output=True,env=audit_env,timeout=180)
        except subprocess.TimeoutExpired as error:
            def decoded(value):
                return value.decode(errors='replace') if isinstance(value,bytes) else value or ''
            args.output.with_name(stem+'.json').write_text(decoded(error.stdout))
            args.output.with_name(stem+'.stderr.log').write_text(decoded(error.stderr)+'\nsecurity audit timed out\n')
            raise ValueError('security audit timed out; partial evidence retained') from error
        args.output.with_name(stem+'.json').write_text(completed.stdout)
        args.output.with_name(stem+'.stderr.log').write_text(completed.stderr)
        try:
            parsed=json.loads(completed.stdout)
        except json.JSONDecodeError as error:
            raise ValueError('security audit returned invalid JSON; raw evidence retained') from error
        if re.search(r'(?m)^error:',completed.stderr):
            raise ValueError('security audit could not inspect the dependency index; raw evidence retained')
        return completed,parsed
    workspace_result,workspace_audit=run_audit(lock,'security-audit-workspace-'+args.output.stem)
    filtered_result,audit=run_audit(filtered_lock,'security-audit-'+args.output.stem)
    if filtered_result.returncode or audit.get('vulnerabilities',{}).get('count')!=0 or audit.get('warnings') or audit.get('settings',{}).get('ignore'):
        raise ValueError('shipped Runtime dependency graph has unresolved or ignored security findings')
    if hashlib.sha256(lock.read_bytes()).hexdigest()!=lock_digest:
        raise ValueError('source lock changed during audit')
    workspace_findings=sorted({item.get('advisory',{}).get('id','') for item in workspace_audit.get('vulnerabilities',{}).get('list',[]) if item.get('advisory',{}).get('id')})
    workspace_warnings=sorted(workspace_audit.get('warnings',{}))
    security={'sourceLockSha256':lock_digest,'database':audit['database'],
              'vulnerabilityCount':0,'warnings':{},'ignoredAdvisories':[],
              'graph':'shipped-runtime-default-features',
              'dependencyCount':audit.get('lockfile',{}).get('dependency-count',0)}
    workspace_security={'sourceLockSha256':lock_digest,'database':workspace_audit.get('database',{}),
                        'vulnerabilityCount':workspace_audit.get('vulnerabilities',{}).get('count',0),
                        'advisoryIds':workspace_findings,'warnings':workspace_warnings,
                        'ignoredAdvisories':workspace_audit.get('settings',{}).get('ignore',[]),
                        'reachableInShippedRuntime':False,
                        'reason':'the full workspace lock includes optional analytics dependencies absent from the shipped rill-runtime cargo tree'}
    if not re.fullmatch('[a-f0-9]{64}',args.sdk_archive_sha256):raise ValueError('missing SDK archive identity')
    config=args.config_log.read_bytes()
    if re.search(rb'(^|[\s])error:|recursive dependency detected',config):raise ValueError('SDK configuration evidence contains an error')
    sdk={'configurationLogSha256':hashlib.sha256(config).hexdigest(),'archiveSha256':args.sdk_archive_sha256,'openwrtVersion':args.openwrt_version,'feeds':inspect_feeds(args.sdk_dir)}
    result={'schemaVersion':1,'channel':args.channel,**target,**actual,
            'package':package,'upstream':upstream,'qualificationState':'PASS',
            'build':{'rustToolchain':compiler.split()[1],
                     'sourceLockSha256':hashlib.sha256((args.source_dir/'Cargo.lock').read_bytes()).hexdigest(),
                     'runtimeFeatures':['wasm'],'defaultFeatures':True,'sourcePatches':patches,'verifiedSource':source_identity},
            'sdk':sdk,'securityAudit':security,'workspaceSecurityAudit':workspace_security,
            'resolvedWasmtime':{'engine':engine_name,'features':sorted(features)}}
    args.output.write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':main()
