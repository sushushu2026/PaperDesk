"""Run with PYTHONPATH set to src. No network and no personal library."""
from pathlib import Path
import os, time, tempfile, traceback
from PIL import ImageGrab, ImageChops

def main(tmp):
    os.environ['LOCALAPPDATA']=tmp
    import reader
    errors=[]
    calls=[]
    failures=[2]
    def bridge(self,*args,value=None):
        if args[0]=='--state':return 'aliyun\ttest'
        calls.append(value)
        if value.startswith('Second') and failures[0]:
            failures[0]-=1
            raise RuntimeError('阿里云翻译服务暂时异常 (10002)')
        return '译文'+str(len(calls))
    reader.Reader.bridge=bridge
    a=reader.Reader()
    a.report_callback_exception=lambda *args: (errors.append(args[1]),traceback.print_exception(*args))
    def step(ms):
        a.after(ms,a.quit)
        a.mainloop()
        assert not errors,errors
    def finish():
        for _ in range(180):
            step(45)
            if not a.translation_busy:return
        raise AssertionError('timeout')
    try:
        a.geometry('1200x680+20+20')
        a.store.create_folder(0,'Inductorless Soft Switching Study 2026 压电超声测试文献')
        a.store.create_folder(0,'short')
        a.refresh_library()
        step(500)
        tree=a.library
        key=tree.get_children()[0]
        x,y,w,h=tree.bbox(key)
        title=tree.item(key,'text')
        def pixels():
            dx=tree.winfo_rootx()-a.winfo_rootx()
            dy=tree.winfo_rooty()-a.winfo_rooty()
            return ImageGrab.grab(window=a.winfo_id()).crop((dx+42,dy+y,dx+w,dy+y+h)).convert('RGB')
        for _ in range(2):
            tree.event_generate('<Motion>',x=57,y=y+8)
            step(880)
            first=None if os.environ.get('GITHUB_ACTIONS') else pixels()
            start=tree.item(key,"text")
            step(680)
            print(start,'->',tree.item(key,'text'))
            assert start!=tree.item(key,'text')
            if first is not None:assert ImageChops.difference(first,pixels()).getbbox(), 'row pixels unchanged'
            tree.event_generate('<Leave>')
            step(90)
            assert tree.item(key,'text').endswith('…') and not a.marquee_job and not a.marquee_state
        print('Treeview title moved twice and restored')
        a.show_selection_text('First test sentence. Second test sentence.')
        a.translate(manual=True)
        finish()
        assert len(calls)==4 and a.saved_result=='译文1 译文4',(calls,a.saved_result)
        a.translate(manual=True)
        finish()
        assert len(calls)==6 and a.saved_result=='译文5 译文6'
        failures[0]=3
        a.translate(manual=True)
        finish()
        assert not a.saved_result and '未译' in a.translation.markup()
        a.translate(manual=True)
        finish()
        assert len(calls)==11 and a.saved_result=='译文7 译文11',(calls,a.saved_result)
        print('Translation: transient retry, manual refresh, failed sentence retry OK')
    finally:a.destroy()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:main(tmp)
