import {useEffect,useRef,useState} from "react";
import {getEntries} from "../api/client";
import type {Listing,Places} from "../api/client";
import {calm,kindOf,useStage} from "../components/Cabinet";
import type {Card} from "../components/Cabinet";
import {Button,FileActions,NO_REPLY,Notice,cardHint,message,openCard,plural,size} from "../components/ui";
import {favourite,reading,visible} from "./Home";

const CARDS=8;
const length=(listing:Listing)=>listing.folders.length+listing.files.length;

export function Drawers({places,place,folder,inside,start,setStart,peek,go,toSettings,toHelp}:{
  places:Places;place:string;folder:string;inside:boolean;
  /** The first row of the list that stands in the drawer. Back returns to it. */
  start:number;setStart:(start:number)=>void;
  /** Opens a drawer without adding a step to Back. */
  peek:(place:string)=>void;go:(place:string,folder:string,inside:boolean)=>void;toSettings:()=>void;toHelp:()=>void;
}) {
  const drawers=visible(places);
  const open=drawers.find(item=>item.id===place)||favourite(drawers);
  const id=open?.id||"", spot=id+"/"+folder;
  const [listing,setListing]=useState<Listing|null>(null);
  const [shown,setShown]=useState("");
  const [failure,setFailure]=useState("");
  const [note,setNote]=useState("");
  const [hover,setHover]=useState("");
  const [attempt,setAttempt]=useState(0);
  const list=useRef<HTMLUListElement|null>(null);
  const timer=useRef(0), quiet=useRef(0), scrolled=useRef(false), fetching=useRef(false);
  const wanted=useRef(start);
  wanted.current=start;
  // Files keep arriving while a drawer is read, but the open list only changes when that drawer is done.
  const settled=open?.state==="reading"?"":open?.scanned_at||"";
  useEffect(()=>()=>window.clearTimeout(timer.current),[]);
  useEffect(()=>{
    let live=true;
    setFailure("");setHover("");setNote("");
    if(!id)return;
    void (async()=>{
      try {
        let value=await getEntries(id,folder||undefined);
        // Coming back to a later part of a long list needs the parts before it as well.
        while(live&&value.next!=null&&length(value)<wanted.current+CARDS){
          const more=await getEntries(id,folder||undefined,value.next);
          value={...value,files:[...value.files,...more.files],next:more.next};
        }
        if(live){setListing(value);setShown(spot)}
      } catch(error){
        if(!live)return;
        setListing(null);
        if(open?.scanned_at||folder)setFailure(message(error,"This drawer could not be read."));
      }
    })();
    return()=>{live=false};
  },[id,folder,attempt,settled]);
  const ready=listing&&shown===spot?listing:null;
  const total=ready?ready.folders.length+ready.count:0;
  async function more() {
    if(!ready||ready.next==null||fetching.current)return;
    fetching.current=true;
    try {
      const value=await getEntries(id,folder||undefined,ready.next);
      setListing(now=>now===ready?{...ready,files:[...ready.files,...value.files],next:value.next}:now);
    } finally{fetching.current=false}
  }
  async function flip(next:number) {
    try {
      if(ready&&next+CARDS>length(ready))await more();
      setHover("");setStart(next);
    } catch(error){setFailure(message(error,"More files could not be loaded."))}
  }
  // Next and Previous bring the same rows into the list. Scrolling the list brings its rows into the drawer.
  useEffect(()=>{
    const box=list.current, row=box?.children[start] as HTMLElement|undefined;
    if(scrolled.current){scrolled.current=false;return}
    if(!box||!row)return;
    quiet.current=performance.now()+900;
    box.scrollTo({top:start?row.offsetTop:0,behavior:calm()?"auto":"smooth"});
  },[start,!!ready,spot]);
  function follow() {
    const box=list.current;
    if(!box||!ready)return;
    if(ready.next!=null&&box.scrollTop+box.clientHeight*3>box.scrollHeight)
      void more().catch(error=>setFailure(message(error,"More files could not be loaded.")));
    if(performance.now()<quiet.current)return;
    window.clearTimeout(timer.current);
    timer.current=window.setTimeout(()=>{
      const rows=[...box.children] as HTMLElement[];
      const end=box.scrollTop+box.clientHeight>=box.scrollHeight-4;
      const top=rows.findIndex(row=>row.offsetTop+row.offsetHeight/2>box.scrollTop);
      const next=Math.max(0,end&&ready.next==null?rows.length-CARDS:top);
      if(next!==wanted.current){scrolled.current=true;setStart(next)}
    },140);
  }
  const all:Card[]=ready?[
    ...ready.folders.map(item=>({id:item.id,name:item.name,kind:"Folder",hint:"Click to look inside"})),
    ...ready.files.map(file=>({id:file.id,name:file.name,kind:kindOf(file.ext),hint:inside?cardHint(file):"Click to look inside"}))]:[];
  // The first file of the list stands at the front, where it is easiest to read.
  const cards=all.slice(start,start+CARDS).reverse();
  useStage({view:inside?"home":"drawers",drawers,open:id,cards,hover,onOpen:peek,onHover:setHover,
    onEnter:next=>go(next,next===id?folder:"",!(inside&&next===id)),
    onPick:picked=>{
      const file=ready?.files.find(item=>item.id===picked);
      if(!inside)go(id,folder,true);
      else if(file){setNote("");openCard(file).then(setNote).catch(error=>setNote(message(error,NO_REPLY)))}
      else go(id,picked,true);
    }});
  const row=(key:string,index:number)=>({onMouseEnter:()=>setHover(key),onMouseLeave:()=>setHover(""),
    className:`row${hover===key?" row--on":""}${total>CARDS&&index>=start&&index<start+CARDS?" row--in":""}`});
  const here=ready&&ready.trail.length>1?ready.trail.at(-1)!.name:"";
  return <section className="page half stack">
    <h1>{inside&&open?here||open.label:"Drawers"}</h1>
    {inside?<p className="muted">Point at a file to lift it out. Click it to open it.</p>:<div>
      <p className="muted">Each drawer is a place on this laptop, such as Downloads or your D drive. Point at one to open it. Click it to look inside.</p>
      <p><a href="/help" onClick={event=>{if(event.metaKey||event.ctrlKey||event.shiftKey)return;event.preventDefault();toHelp()}}>How to use Findit</a></p></div>}
    {!drawers.length?<Notice action={<Button onClick={toSettings}>Open settings</Button>}>There are no drawers to show. Choose them in Settings.</Notice>:<>
      {inside?<div className="actions">
        <Button onClick={()=>go(id,"",false)}>All drawers</Button>
        {ready&&ready.trail.length>1&&<Button onClick={()=>go(id,ready.trail.length>2?ready.trail.at(-2)!.id:"",true)}>Up a folder</Button>}
        {total>CARDS&&<><Button disabled={!start} onClick={()=>void flip(Math.max(0,start-CARDS))}>Previous</Button>
          <Button kind="primary" disabled={start+CARDS>=total} onClick={()=>void flip(start+CARDS)}>Next</Button></>}
      </div>:<div className="filters">
        <label className="field grow">Open drawer<select value={id} onChange={event=>peek(event.target.value)}>
          {drawers.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
        <Button kind="primary" onClick={()=>go(id,folder,true)}>Look inside</Button></div>}
      {inside&&total>0&&<p className="strong" role="status">{total>CARDS?`${(start+1).toLocaleString()} to ${Math.min(total,start+CARDS).toLocaleString()} of ${total.toLocaleString()} in the drawer`:plural(total,"item")}</p>}
      {note&&<p className="toast" role="status">{note}</p>}
      {places.state==="reading"&&<p role="status" className="strong">{reading(places)}</p>}
      {open?.state==="missing"&&<Notice>This drawer isn't connected right now. These are the names Findit last saw.</Notice>}
      {failure&&<Notice error action={<Button onClick={()=>folder?go(id,"",inside):setAttempt(value=>value+1)}>{folder?"Back to the drawer":"Try again"}</Button>}>{failure}</Notice>}
      {listing&&<div className="panel">
        <nav className="crumbs" aria-label="Folder">{listing.trail.map((step,i)=>i===listing.trail.length-1?
          <span key={step.id} aria-current="location">{step.name}</span>:
          <span key={step.id}><Button kind="quiet" onClick={()=>go(id,i?step.id:"",inside)}>{step.name}</Button>/</span>)}</nav>
        <p className="panel-head">{listing.folders.length>0&&plural(listing.folders.length,"folder")+(listing.count?", ":"")}{(listing.count>0||!listing.folders.length)&&plural(listing.count,"file")}</p>
        <ul className="rows rows--scroll" ref={list} onScroll={follow}>
          {listing.folders.map((item,i)=><li key={item.id} {...row(item.id,i)}><span className="row-name">
            <Button kind="quiet" onClick={()=>go(id,item.id,inside)}>{item.name}</Button></span><span className="row-side">Folder</span></li>)}
          {listing.files.map((file,i)=><li key={file.id} {...row(file.id,listing.folders.length+i)}>
            <span className="row-name">{file.name}<span className="row-size">{size(file.size)}</span></span><FileActions file={file} compact/></li>)}
        </ul>
      </div>}
    </>}
  </section>;
}
