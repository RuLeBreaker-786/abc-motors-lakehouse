from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import subprocess,sys,tempfile
root=Path(__file__).resolve().parent
build=root/"build"
build.mkdir(exist_ok=True)
with ZipFile(build/"processor.zip","w",ZIP_DEFLATED) as z:
    for p in (root/"src").glob("*.py"):
        z.write(p,p.name)
if "--layer" in sys.argv:
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/"python"
        subprocess.run([sys.executable,"-m","pip","install","--only-binary=:all:","--platform","manylinux_2_28_x86_64","--python-version","3.12","--implementation","cp","--abi","cp312","--no-compile","--target",str(dest),"pyarrow==19.0.1"],check=True)
        with ZipFile(build/"arrow.zip","w",ZIP_DEFLATED) as z:
            for p in dest.rglob("*"):
                if p.is_file() and "tests" not in p.parts:
                    z.write(p,p.relative_to(tmp).as_posix())
