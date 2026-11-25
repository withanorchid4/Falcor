"""Extract only the native sample's support textures from AMD's official ZIP.

HTTP byte ranges avoid downloading the unrelated multi-GB sample scenes.
zipfile verifies the CRC of each extracted entry; manifest records SHA256.
"""
import concurrent.futures,hashlib,io,json,urllib.request,zipfile,zlib
from pathlib import Path
URL='https://ffx-sdk-assets.amdgameeng.com/assets/ffx-sdk-media-bundle-26062024.zip'
ROOT=Path(__file__).resolve().parents[2]
SDK=ROOT/'build/amd-native/FidelityFX-SDK'

def fetch_one(start,end):
    req=urllib.request.Request(URL,headers={'Range':f'bytes={start}-{end}'})
    with urllib.request.urlopen(req,timeout=60) as r:
        if r.status!=206:raise RuntimeError('Server did not honor range request')
        return r.read()
def fetch(start,end):
    spans=[(x,min(x+262143,end)) for x in range(start,end+1,262144)]
    if len(spans)==1:return fetch_one(*spans[0])
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        return b''.join(pool.map(lambda q:fetch_one(*q),spans))
class RemoteZip(io.RawIOBase):
    def __init__(self,size):self.size=size;self.pos=0
    def seekable(self):return True
    def readable(self):return True
    def tell(self):return self.pos
    def seek(self,offset,whence=0):
        self.pos=offset if whence==0 else self.pos+offset if whence==1 else self.size+offset
        return self.pos
    def read(self,n=-1):
        n=min(self.size-self.pos,n if n>=0 else self.size-self.pos)
        if n>32*1024*1024:raise RuntimeError('Unexpected large ZIP range')
        if n<=0:return b''
        data=fetch(self.pos,self.pos+n-1);self.pos+=len(data);return data

def main():
    req=urllib.request.Request(URL,headers={'Range':'bytes=0-0'})
    with urllib.request.urlopen(req,timeout=30) as r:
        if r.status!=206:raise RuntimeError('Byte ranges required')
        size=int(r.headers['Content-Range'].split('/')[-1])
    with zipfile.ZipFile(RemoteZip(size)) as z:
        entries=[i for i in z.infolist() if '/Textures/Noise/LDR_RG01_' in '/'+i.filename or i.filename.endswith(('BrdfLut.dds','mud_road_puresky_Diffuse.dds','mud_road_puresky_Specular.dds'))]
    print('Selected',len(entries),'files;',sum(i.compress_size for i in entries),'compressed bytes',flush=True)
    for i in entries:print(i.filename,i.file_size,flush=True)
    def extract(info):
        name=info.filename.replace('\\','/');parts=name.split('/')
        if 'Textures' in parts:relative=Path(*parts[parts.index('Textures'):])
        elif 'IBL' in parts:relative=Path(*parts[parts.index('IBL'):])
        else:raise ValueError(name)
        target=(SDK/'media'/relative).resolve();base=(SDK/'media').resolve()
        if not target.is_relative_to(base):raise ValueError('Unsafe archive path')
        data=target.read_bytes() if target.exists() else b''
        if len(data)!=info.file_size or zlib.crc32(data)!=info.CRC:
            with zipfile.ZipFile(RemoteZip(size)) as z:data=z.read(info.filename)
            target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
        return dict(source=info.filename,path=str(target.relative_to(SDK)),bytes=len(data),crc32=info.CRC,sha256=hashlib.sha256(data).hexdigest())
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:manifest=list(pool.map(extract,entries))
    (SDK.parent/'support-media.json').write_text(json.dumps(dict(url=URL,archive_bytes=size,files=manifest),indent=2))
    print('Extracted support textures',flush=True)
if __name__=='__main__':main()
