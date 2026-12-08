"""Verify a built .deb in a temporary directory; never install/start services."""
import argparse
import gzip
import os
from pathlib import Path
import subprocess
import sys
import tempfile

parser=argparse.ArgumentParser()
parser.add_argument('package',type=Path)
args=parser.parse_args()
source=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as temp:
    root=Path(temp)/'root';control=Path(temp)/'control'
    subprocess.run(['dpkg-deb','--extract',str(args.package),str(root)],check=True)
    subprocess.run(['dpkg-deb','--control',str(args.package),str(control)],check=True)
    assert subprocess.check_output(['dpkg-deb','-f',str(args.package),'Package'],text=True).strip()=='allmon3'
    assert not any('addons' in p.parts or 'announcements-manager' in p.name for p in root.rglob('*'))
    checked=0
    for original in (source/'src/asl_allmon').rglob('*.py'):
        dest=root/'usr/lib/python3/dist-packages'/original.relative_to(source/'src')
        assert dest.read_bytes()==original.read_bytes(),str(dest)
        checked+=1
    for name in ['audio.js','logs.js','index.js','functions.js']:
        assert (root/'usr/share/allmon3/js'/name).read_bytes()==(source/'web/js'/name).read_bytes()
    assert (root/'usr/share/allmon3/index.html').read_bytes()==(source/'web/index.html').read_bytes()
    assert (root/'usr/share/allmon3/css/audio.css').read_bytes()==(source/'web/css/audio.css').read_bytes()
    for name in ['announcements.ini','speech.ini','time.ini','logging-nodes.json']:
        assert (root/'etc/allmon3'/name).read_bytes()==(source/'conf'/name).read_bytes()
    for name in ['audio-player.md','log-viewer.md','say-time.md','direct-integration-review.md']:
        dest=root/'usr/share/doc/allmon3'/name
        actual=dest.read_bytes() if dest.exists() else gzip.decompress(dest.with_suffix(dest.suffix+'.gz').read_bytes())
        assert actual==(source/'doc'/name).read_bytes()
    for name in ['log-reader','connection-log']:
        dest=root/'usr/lib/allmon3'/name
        assert dest.read_bytes()==(source/'src/helpers'/name).read_bytes()
        assert dest.stat().st_mode & 0o777 == 0o755
    assert (root/'etc/sudoers.d/allmon3-logs').stat().st_mode & 0o777 == 0o440
    for extension in ['service','timer']:
        name='allmon3-audio-tot-recovery.'+extension
        matches=list(root.glob('*/lib/systemd/system/'+name))+list(root.glob('lib/systemd/system/'+name))
        assert len(matches)==1
        assert matches[0].read_bytes()==(source/'debian'/name).read_bytes()
    postinst=(control/'postinst').read_text()
    assert "deb-systemd-helper enable 'allmon3-audio-tot-recovery.timer'" in postinst
    for script in ['preinst','postinst','prerm','postrm']:
        if (control/script).exists():subprocess.run(['sh','-n',str(control/script)],check=True)
    env={**os.environ,'PYTHONPATH':str(root/'usr/lib/python3/dist-packages')}
    # argparse exits before configuration reads, leases or AMI activity.
    subprocess.run([sys.executable,'-m','asl_allmon.audio_tot','--help'],env=env,check=True,stdout=subprocess.DEVNULL)
    print(f'PASS package payload: {checked} Python sources, static web assets, configs/docs, executable helpers, sudoers permissions, recovery entrypoint and timer, maintainer-script syntax; no plugin payload. Not installed.')
