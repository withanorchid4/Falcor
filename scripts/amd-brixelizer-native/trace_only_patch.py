"""Apply the pinned SDK sample-only patch; reject unrelated edits, idempotently."""
import argparse,subprocess
from pathlib import Path

def main():
    p=argparse.ArgumentParser();p.add_argument('--sdk',type=Path,required=True);a=p.parse_args()
    patch=Path(__file__).with_name('trace-only-sample.patch')
    command=['git','-C',str(a.sdk),'apply']
    if subprocess.run(command+['--reverse','--check',str(patch)],capture_output=True).returncode==0:
        print('TRACE_ONLY_SAMPLE_PATCH_ALREADY_APPLIED');return
    harness=patch.with_name('sample-harness.patch')
    reverse=command+['--reverse','--include=samples/*']
    if subprocess.run(reverse+['--check',str(harness)],capture_output=True).returncode==0:
        subprocess.run(reverse+[str(harness)],check=True)
    subprocess.run(command+['--check',str(patch)],check=True)
    subprocess.run(command+[str(patch)],check=True)
    print('TRACE_ONLY_SAMPLE_PATCH_PASS')
if __name__=='__main__':main()
