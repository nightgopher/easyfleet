"""Enable HTTPS to the enrollment gateway for member nodes, after deploying the gateway."""
from pathlib import Path
import hashlib, tempfile, subprocess, sys, shutil, os

def candidate(src):
    a='  "acls": ['
    if src.count(a)!=1 or 'EasyFleet enrollment' in src:raise ValueError('Unexpected policy layout')
    return src.replace(a,a+'\n    {"action":"accept","proto":"tcp","src":["autogroup:member"],"dst":["100.64.0.1:443"]}, // EasyFleet enrollment')

def publish(h):
    old=Path('/etc/headscale/acl.hujson')
    old_data=old.read_bytes()
    if hashlib.sha256(old_data).hexdigest()!=h: raise ValueError('Policy changed')
    new=candidate(old_data.decode()).encode()
    with tempfile.TemporaryDirectory(prefix='before-enrollment-',dir=old.parent) as staging:
        tmp=Path(staging)/'acl.hujson'
        tmp.write_bytes(new)
        shutil.copystat(old,tmp)
        subprocess.run(['headscale','policy','check','-f',str(tmp)],check=True)
        backup=Path(tempfile.mkdtemp(dir=old.parent,prefix='backup-entry-'))/old.name
        shutil.copy2(old,backup)
        print('Backup',backup,flush=True)
        if old.read_bytes()!=old_data:raise ValueError('Policy changed')
        os.replace(tmp,old)
        try:
            subprocess.run(['systemctl','reload','headscale'],check=True)
            subprocess.run(['systemctl','is-active','headscale'],check=True)
        except BaseException:
            shutil.copy2(backup,old)
            subprocess.run(['systemctl','reload','headscale'],check=True)
            raise
if __name__=='__main__':
    publish(sys.argv[1])
