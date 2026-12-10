"""Check reprojection reuse, disocclusion, reset and deterministic plane radiance."""
from pathlib import Path
import argparse, ctypes as ct, os, json
import numpy as np


def read_exr(path):
    root = Path(__file__).resolve().parents[2] / 'build/windows-vs2022/bin/Release'
    with os.add_dll_directory(str(root)):
        lib = ct.WinDLL(str(root/'FreeImage.dll'))
        for name, args, result in (
            ('GetFileTypeU',[ct.c_wchar_p,ct.c_int],ct.c_int),
            ('LoadU',[ct.c_int,ct.c_wchar_p,ct.c_int],ct.c_void_p),
            ('Unload',[ct.c_void_p],None), ('GetBits',[ct.c_void_p],ct.c_void_p),
            ('GetWidth',[ct.c_void_p],ct.c_uint), ('GetHeight',[ct.c_void_p],ct.c_uint),
            ('GetPitch',[ct.c_void_p],ct.c_uint), ('GetImageType',[ct.c_void_p],ct.c_int)):
            function = getattr(lib,'FreeImage_'+name)
            function.argtypes, function.restype = args,result
        filename = str(Path(path).resolve())
        bitmap = lib.FreeImage_LoadU(lib.FreeImage_GetFileTypeU(filename,0),filename,0)
        assert bitmap, path
        try:
            w,h = lib.FreeImage_GetWidth(bitmap),lib.FreeImage_GetHeight(bitmap)
            channels = {6:1,11:3,12:4}[lib.FreeImage_GetImageType(bitmap)]
            ptr,pitch = lib.FreeImage_GetBits(bitmap),lib.FreeImage_GetPitch(bitmap)
            data = np.stack([np.frombuffer(ct.string_at(ptr+y*pitch,w*channels*4),np.float32).reshape(w,channels)
                             for y in range(h)])[::-1].copy()
            assert np.isfinite(data).all(), path
            return data
        finally: lib.FreeImage_Unload(bitmap)


def check(directory):
    directory=Path(directory)
    assert not (directory/'failure.txt').exists()
    records=json.loads((directory/'complete.json').read_text())
    assert len(records)==39
    report=[]
    for record in records:
        tag=record['tag']
        name=record.get('name','DDGI')
        def read(channel):
            paths=list(directory.glob(f'{tag}.{channel}.*.exr'))
            assert len(paths)==1,(tag,channel,paths)
            return read_exr(paths[0])
        raw,filtered=read(record.get('rawChannel',name+'.color'))[...,:3],read('Accumulate.output')[...,:3]
        reflectance=read(name+'.diffuseReflectance')
        history=read('Accumulate.historyLength')[...,0]
        mask=reflectance[...,0]>.1
        assert mask.sum()>20,(tag,'missing receiver')
        h=history[mask]
        active=record.get('reprojectionExpected',tag not in ('disabled','traditional','gi-off'))
        if not active:
            assert np.max(history)==0,(tag,'history should be inactive')
        elif tag in ('first','reenabled','traditional','sp-return','gi-on','epoch-reset','resize'):
            np.testing.assert_array_equal(h,np.ones_like(h),err_msg=tag)
            np.testing.assert_array_equal(filtered,raw,err_msg=tag+' reset must copy exactly')
        elif tag=='static' or tag.startswith(('pan-','dolly-','rotate-')):
            assert np.median(h)>2,(tag,'camera motion reset or rejected all history',np.median(h))
            assert h.max()<=16,(tag,'unbounded history')
        if tag=='disabled': np.testing.assert_array_equal(filtered,raw)
        if tag=='disocclusion':
            # Newly exposed BACKGROUND was hidden behind the foreground strip.
            # The strip itself remains visible and should correctly keep history.
            paths=list(directory.glob('rotate-07.'+name+'.diffuseReflectance.*.exr'))
            old=read_exr(paths[0])[...,0]>.1
            motion=read('Visibility.mvec')[...,:2]
            height,width=mask.shape
            x,y=np.meshgrid(np.arange(width),np.arange(height))
            bx=np.floor(x+motion[...,0]*width).astype(int)
            by=np.floor(y+motion[...,1]*height).astype(int)
            revealed=(~mask)&(bx>=0)&(by>=0)&(bx+1<width)&(by+1<height)
            for dx,dy in ((0,0),(1,0),(0,1),(1,1)):
                revealed &= old[np.clip(by+dy,0,height-1),np.clip(bx+dx,0,width-1)]
            assert revealed.sum()>20,'fixture did not reveal occluded surfaces'
            np.testing.assert_array_equal(history[revealed],np.ones_like(history[revealed]))
            np.testing.assert_array_equal(filtered[revealed],raw[revealed])
        if tag not in ('gi-off','traditional'):
            assert np.max(abs(filtered[mask]-raw[mask]))<.002,(tag,'radiance drift or cross-surface ghosting')
        report.append({'tag':tag,'receiverPixels':int(mask.sum()),'historyMedian':float(np.median(h)),
                       'historyMax':float(h.max()),'maxColorError':float(np.max(abs(filtered[mask]-raw[mask])))})
    (directory/'checked.json').write_text(json.dumps(report,indent=2))
    print('PASS:',len(records),'motion/reset stages')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    check(parser.parse_args().directory)
