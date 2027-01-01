import {useEffect,useRef,useState} from "react";
import {useStage} from "../components/Cabinet";
import {canListen} from "../components/Microphone";
import {Button} from "../components/ui";

const TOPICS=[["drawers","The drawers"],["find","Find a file"],["meaning","Describe a file"],["voice","Speak"],["documents","Documents"],["missing","File not found"],["privacy","Privacy"],["close","Close Findit"]] as const;

/** The whole manual. It lives in the app so that it works without internet. */
export function Help({navigate}:{navigate:(url:string)=>void}) {
  const [hover,setHover]=useState("");
  const [near,setNear]=useState<string>(TOPICS[0][0]);
  // After a jump the chosen card stands, even when the page is too short to bring its topic to the top.
  const jumped=useRef(0);
  useEffect(()=>{
    // The card of the topic being read stands up in the drawer.
    const follow=()=>{
      if(performance.now()<jumped.current)return;
      const end=innerHeight+scrollY>=document.documentElement.scrollHeight-4;
      const passed=TOPICS.filter(([id])=>(document.getElementById(`help-${id}`)?.getBoundingClientRect().top??Infinity)<innerHeight*.45);
      setNear((end&&scrollY>0?TOPICS.at(-1)!:passed.at(-1)||TOPICS[0])[0]);
    };
    follow();
    window.addEventListener("scroll",follow,{passive:true});
    return()=>window.removeEventListener("scroll",follow);
  },[]);
  const jump=(id:string)=>{
    jumped.current=performance.now()+800;setNear(id);
    const heading=document.getElementById(`help-${id}`);
    heading?.focus({preventScroll:true});heading?.scrollIntoView({block:"start"});
  };
  useStage({view:"home",drawers:[{id:"help",label:"How to use Findit"}],open:"help",hover:hover||near,onHover:setHover,
    cards:TOPICS.map(([id,name])=>({id,name,kind:"Help",hint:"Click to read"})).reverse(),onPick:jump});
  const title=(id:string,text:string)=><h2 id={`help-${id}`} tabIndex={-1} className="anchor">{text}</h2>;
  return <section className="page half stack">
    <h1>How to use Findit</h1>
    <p className="lead">Findit finds a file on this laptop when you don't remember its name or where you saved it.</p>
    <p className="muted">Click a card in the drawer to jump to that topic.</p>
    {/* The same links for the keyboard and screen readers. They appear when they are reached with Tab. */}
    <nav aria-label="Help topics" className="topic-links"><ul className="topics">{TOPICS.map(([id,name])=><li key={id} onMouseEnter={()=>setHover(id)} onMouseLeave={()=>setHover("")}>
      <a href={`#help-${id}`} onClick={event=>{event.preventDefault();jump(id)}}>{name}</a></li>)}</ul></nav>

    {title("drawers","What the drawers are")}
    <p>Each drawer is a real place on this laptop, such as Downloads, Desktop, OneDrive or the D drive. The cards inside are the files and folders that are really there. Findit doesn't move or copy them.</p>
    <ol className="steps">
      <li>Open <strong>Drawers</strong> and point at a drawer to pull it out.</li>
      <li>Click it to go closer.</li>
      <li>Point at a card to lift it out. Click it to open that file, or to go into that folder. The lifted card says what a click does.</li>
      <li>Use <strong>Next</strong> and <strong>Previous</strong> to go through all the cards.</li>
    </ol>
    <p>The list beside the cabinet shows the same files, so you can use that instead. In Settings you can hide a drawer or add any folder as a new one.</p>
    <div className="actions"><Button onClick={()=>navigate("/drawers")}>Open Drawers</Button></div>

    {title("find","Find a file")}
    <p>Type anything you remember on the <strong>Search</strong> page and press Enter:</p>
    <ul className="steps">
      <li>part of its name, such as <strong>budget</strong></li>
      <li>one word from inside it, such as <strong>greenhouse</strong></li>
    </ul>
    <p>Each result shows the sentence that matched and its page or slide. <strong>Open</strong> starts the file. <strong>Show in folder</strong> shows where it is saved.</p>

    {title("meaning","Describe a file")}
    <p>If you remember only what a file was about, describe it: <strong>rent agreement for my hostel room</strong>. Findit compares your description with what each document is about, so the words don't have to match.</p>
    <p>This needs a free program called Ollama with its nomic-embed-text model. Settings shows whether it is ready. Names and words work without it.</p>

    {title("voice","Speak instead of typing")}
    <p>Press the microphone in the search box and say what you remember, in English or Hindi. Choose the language in Settings. Your voice is recognised on this laptop.</p>
    {!canListen()&&<p className="muted">The microphone isn't shown here because this browser can't recognise speech on the laptop. An up-to-date Chrome can.</p>}

    {title("documents","What Documents is for")}
    <p>Most people only need Search and Drawers. Use <strong>Documents</strong> when you want Findit to keep its own private copy of some files, for example the papers for one assignment. You can then search only those files, look for an exact phrase in double quotes, and collect passages with their sources.</p>
    <p>Adding files there needs Ubuntu (WSL) on Windows.</p>

    {title("missing","When a file isn't found")}
    <ul className="steps">
      <li>Is it new? Open Settings and choose <strong>Check the laptop again</strong>.</li>
      <li>Is it a scan or a photo? Findit can't read text in pictures, so search for its name.</li>
      <li>Is it only in OneDrive's cloud? Findit knows its name but doesn't download it. Open it once from File Explorer, then check the laptop again.</li>
      <li>Is its drawer hidden? Settings lists every drawer.</li>
    </ul>

    {title("privacy","What Findit keeps")}
    <p>Findit keeps a list of your file names and the text of your documents in one private folder on this laptop. Nothing is sent anywhere. Hide a drawer or turn off reading in Settings, and Findit deletes what it kept about it. Your own files are never changed.</p>

    {title("close","Close Findit")}
    <p>Findit keeps working in the background after you close its window, so it can finish reading. To stop it, choose <strong>Close Findit</strong> at the end of Settings.</p>
    <div className="actions"><Button onClick={()=>navigate("/settings")}>Open Settings</Button></div>
  </section>;
}
