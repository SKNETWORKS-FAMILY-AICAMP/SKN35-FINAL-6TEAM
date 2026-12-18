import {spawn} from 'node:child_process';
import {once} from 'node:events';
export function recordFunctionalTab(page, output) {
  const ffmpeg = spawn('ffmpeg', [
    '-hide_banner','-loglevel','error','-y','-f','image2pipe','-framerate','4',
    '-vcodec','mjpeg','-i','pipe:0','-vf','scale=trunc(iw/2)*2:trunc(ih/2)*2',
    '-c:v','libx264','-pix_fmt','yuv420p','-g','4',
    '-movflags','+frag_keyframe+empty_moov+default_base_moof',output
  ], {windowsHide:true,stdio:['pipe','ignore','inherit']});
  const finished = once(ffmpeg,'close');
  ffmpeg.stdin.on('error',()=>{});
  let running=true;
  const task=(async()=>{
    while(running&&!page.isClosed()&&ffmpeg.exitCode===null){
      const start=Date.now();
      const image=await page.screenshot({
        type:'jpeg',quality:70,timeout:1200,
        mask:[page.locator('input[name=userId], input[type=password], input[autocomplete=username]')]
      }).catch(()=>null);
      if(image&&running&&ffmpeg.exitCode===null) ffmpeg.stdin.write(image);
      await new Promise(resolve=>setTimeout(resolve,Math.max(0,250-(Date.now()-start))));
    }
  })();
  return async()=>{running=false;await task;ffmpeg.stdin.end();const [code]=await finished;if(code!==0)throw Error('Recording failed: '+code);};
}
