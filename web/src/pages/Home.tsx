import {useEffect,useRef,useState} from "react";
import type {FormEvent} from "react";
import {findMatches,getRecent,scanPlaces} from "../api/client";
import type {LocalFile,Matches,Place,Places} from "../api/client";
import {kindOf,useStage} from "../components/Cabinet";
import type {Card} from "../components/Cabinet";
import {Microphone} from "../components/Microphone";
import {Button,NO_REPLY,Notice,cardHint,message,openCard,plural} from "../components/ui";

export const LEAST=2;
export const visible=(places:Places)=>places.items.filter(item=>!item.hidden);

/** The drawer to open when nobody has chosen one. */
export const favourite=(drawers:Place[]):Place|undefined=>
  drawers.find(item=>item.kind==="downloads"&&item.files)||drawers.find(item=>item.files)||drawers[0];

export function reading(places:Places) {
  const place=places.items.find(item=>item.state==="reading");
  return `Looking through ${place?.label||"this laptop"}. ${plural(places.items.reduce((sum,item)=>sum+item.files,0),"file")} so far.`;
}

export function Home({places,refresh,query,setQuery,submit,toDrawers}:{
  places:Places;refresh:()=>void;query:string;setQuery:(value:string)=>void;submit:(value?:string)=>void;toDrawers:(id:string)=>void;
}) {
  const [found,setFound]=useState<Matches|null>(null);
  const [recent,setRecent]=useState<Record<string,LocalFile[]>>({});
  const [failure,setFailure]=useState("");
  const [note,setNote]=useState("");
  const scans=useRef(0);
  const drawers=visible(places);
  const text=query.trim();
  const fallback=favourite(drawers);
  const open=found?.items[0]?.place||fallback?.id||"";
  const matched=(found?.items||[]).filter(item=>item.place===open).slice(0,4);

  useEffect(()=>{
    if(text.length<LEAST||places.state==="new"){setFound(null);setFailure("");return}
    const control=new AbortController();
    const timer=setTimeout(()=>findMatches({query:text,limit:30},control.signal).then(value=>{
      scans.current++;setFound(value);setFailure("");
    }).catch(error=>{if(!control.signal.aborted){setFound(null);setFailure(message(error,"Findit is not responding. Check that it is still running."))}}),180);
    return()=>{clearTimeout(timer);control.abort()};
  },[text,places.state]);
  useEffect(()=>setNote(""),[text]);
  // The page is for searching, so typing works at once.
  const ready=places.state!=="new";
  useEffect(()=>{if(ready)document.getElementById("findit-query")?.focus({preventScroll:true})},[ready]);
  useEffect(()=>{
    if(!open||recent[open])return;
    let live=true;
    getRecent(open).then(value=>{if(live&&value.items.length)setRecent(prior=>({...prior,[open]:value.items}))}).catch(()=>{});
    return()=>{live=false};
  },[open,recent,places]);

  const card=(file:LocalFile,up:boolean):Card=>({id:file.id,name:file.name,kind:kindOf(file.ext),up,hint:cardHint(file)});
  const others=(recent[open]||[]).filter(file=>!matched.some(item=>item.id===file.id)).slice(0,8-matched.length);
  // Matches are spread between other files, so each raised card can be read.
  const cards:Card[]=[];
  const rest=others.map(file=>card(file,false));
  for(const file of matched){cards.push(card(file,true));if(rest.length)cards.push(rest.shift()!)}
  useStage({view:"home",drawers,open,cards:[...rest,...cards.reverse()],scan:found?scans.current:0,
    onPick:id=>{
      const file=[...matched,...recent[open]||[]].find(item=>item.id===id);
      if(file)openCard(file).then(setNote).catch(error=>setNote(message(error,NO_REPLY)));
    },onOpen:toDrawers});

  function send(event:FormEvent){event.preventDefault();if(text)submit()}
  if(places.state==="new")return <section className="page half home stack front">
    <h1>Let Findit look through this laptop</h1>
    <p className="muted lead">Findit lists the files in your drives and folders, then reads the text of your documents so you can find them by what is inside. Nothing leaves this laptop.</p>
    <div className="actions"><Button kind="primary" onClick={()=>{setFailure("");void scanPlaces().then(refresh).catch(error=>setFailure(message(error,"The laptop could not be checked.")))}}>
      Look through this laptop</Button></div>
    <p className="muted">Windows, installed programs, hidden folders and key files are left out. You can hide any drawer, or turn off reading, in Settings.</p>
    {failure&&<Notice error>{failure}</Notice>}
  </section>;
  const status=failure?"":text.length>=LEAST&&found?(found.total?found.total>=100?"More than 100 files match":`${plural(found.total,"file")} ${found.total===1?"matches":"match"}`:"Nothing matches yet. Press Search to look by meaning too."):
    places.state==="reading"?reading(places):`${plural(drawers.reduce((sum,item)=>sum+item.files,0),"file")} in ${plural(drawers.length,"drawer")}`;
  return <section className="page half home stack front">
    <h1>Pull the right file from your laptop</h1>
    <p className="muted lead">Type a name, any word from inside the file, or what it was about. Nothing leaves this laptop.</p>
    <form className="stack" style={{gap:10}} role="search" onSubmit={send}>
      <label className="strong" htmlFor="findit-query">What do you remember about it?</label>
      <div className="query"><input id="findit-query" type="search" autoComplete="off" maxLength={400} value={query} onChange={event=>setQuery(event.target.value)}/>
        <Microphone heard={setQuery} done={value=>{setQuery(value);submit(value)}}/>
        <Button type="submit" kind="primary" disabled={!text}>Search</Button></div>
    </form>
    <div><p className="strong" role="status">{status}</p><p className="toast" role="status">{note}</p></div>
    {failure&&<Notice error>{failure}</Notice>}
  </section>;
}
