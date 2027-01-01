import {useEffect,useRef,useState} from "react";

/** Speech is recognised on this laptop or not at all, because browsers otherwise send the recording to a server. */
interface Heard {results:ArrayLike<ArrayLike<{transcript:string}>&{isFinal:boolean}>}
interface Recognition {
  lang:string;processLocally:boolean;interimResults:boolean;start:()=>void;stop:()=>void;abort:()=>void;
  onresult:((event:Heard)=>void)|null;onerror:((event:{error:string})=>void)|null;onend:(()=>void)|null;
}
type Options={langs:string[];processLocally:boolean};
interface Engine {
  new():Recognition;prototype:Recognition;
  available?:(options:Options)=>Promise<"available"|"downloadable"|"downloading"|"unavailable">;install?:(options:Options)=>Promise<boolean>;
}
const engine=()=>(window as unknown as {SpeechRecognition?:Engine}).SpeechRecognition;
export const canListen=()=>{const found=engine();return !!found?.available&&!!found.install&&"processLocally" in found.prototype};

export const LANGUAGES=[["en-US","English (US)"],["en-IN","English (India)"],["en-GB","English (UK)"],["hi-IN","Hindi"]] as const;
const KEY="findit-voice";
export const voice=()=>{try{return localStorage.getItem(KEY)||"en-US"}catch{return "en-US"}};
export const setVoice=(value:string)=>{try{localStorage.setItem(KEY,value)}catch{/* The choice then lasts for this tab only. */}};

const PROBLEMS:Record<string,string>={
  "not-allowed":"Findit can't use the microphone. Allow it from the icon beside the address, then try again.",
  "service-not-allowed":"Findit can't use the microphone. Allow it from the icon beside the address, then try again.",
  "audio-capture":"No microphone was found.","no-speech":"Findit didn't hear anything. Try again a little closer to the microphone.",
};

export function Microphone({heard,done}:{heard:(text:string)=>void;done:(text:string)=>void}) {
  const [state,setState]=useState<"idle"|"preparing"|"listening">("idle");
  const [note,setNote]=useState("");
  const current=useRef<Recognition|null>(null);
  const live=useRef(true);
  const calls=useRef({heard,done});
  calls.current={heard,done};
  useEffect(()=>{live.current=true;return()=>{live.current=false;current.current?.abort()}},[]);
  if(!canListen())return null;

  async function listen() {
    if(state==="listening"){current.current?.stop();return}
    const Engine=engine()!, options={langs:[voice()],processLocally:true};
    setNote("");setState("preparing");
    try {
      let ready=await Engine.available!(options);
      if(ready==="unavailable")throw new Error("Chrome can't recognise this language on the laptop. Choose another one in Settings.");
      if(ready!=="available"){
        setNote("Chrome is downloading its speech pack, about 60 MB. This happens once.");
        ready=await Engine.install!(options)?"available":"unavailable";
        if(ready!=="available")throw new Error("The speech pack could not be downloaded. Check the internet connection and try again.");
      }
      if(!live.current)return;
      const recognition=current.current=new Engine();
      let text="", failed=false;
      recognition.lang=voice();recognition.processLocally=true;recognition.interimResults=true;
      recognition.onresult=event=>{
        text=Array.from(event.results).map(result=>result[0].transcript).join(" ").trim().replace(/[.?!।]+$/,"");
        calls.current.heard(text);
      };
      recognition.onerror=event=>{
        failed=true;
        if(live.current&&event.error!=="aborted")setNote(PROBLEMS[event.error]||"Voice search stopped. Try again.");
      };
      recognition.onend=()=>{
        if(!live.current)return;
        setState("idle");
        if(!failed)setNote("");
        if(text&&!failed)calls.current.done(text);
      };
      recognition.start();
      setNote("Listening. Say a name, a word or what the file was about.");setState("listening");
    } catch(error){if(live.current){setState("idle");setNote(error instanceof Error&&error.name==="Error"?error.message:"Voice search could not start.")}}
  }
  return <><button type="button" className="mic" aria-label={state==="listening"?"Stop listening":"Search by voice"} aria-pressed={state==="listening"}
    disabled={state==="preparing"} onClick={()=>void listen()}>
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg></button>
    <span className="mic-note" role="status">{note}</span></>;
}
