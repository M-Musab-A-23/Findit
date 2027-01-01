import {useEffect,useRef,useState} from "react";
import {findFiles,findMatches,getProgress} from "../api/client";
import type {Found,LocalFile,Match,Matches,Places,Progress} from "../api/client";
import {kindOf,useStage} from "../components/Cabinet";
import {Button,FileActions,Marked,Notice,day,locationText,message,plural,quoted,size} from "../components/ui";
import {reading,visible} from "./Home";

export interface NameFilters {place:string; group:string; date:string}
export const noFilters:NameFilters={place:"",group:"",date:""};
const GROUPS=[["documents","Documents"],["pictures","Pictures"],["video","Video"],["audio","Audio"],["code","Code"],["archives","Archives"]];

/** Highlights each search word inside a name, matching without regard to case. */
function Name({text,words}:{text:string;words:string[]}) {
  if(!words.length)return <>{text}</>;
  const pattern=new RegExp(`(${words.map(word=>word.replace(/[.*+?^${}()|[\]\\]/g,"\\$&")).join("|")})`,"giu");
  return <>{text.split(pattern).map((part,i)=>i%2?<mark key={i}>{part}</mark>:part)}</>;
}

const PAUSED:Record<string,string>={
  low_memory:"Search by meaning is paused because the laptop is low on memory. Names and words still work.",
  no_service:"Search by meaning needs Ollama, which isn't running. Names and words still work.",
  no_model:"Search by meaning needs the nomic-embed-text model in Ollama. Names and words still work.",
  model_error:"Search by meaning isn't responding. Names and words still work.",
};
const FEW=2;
const capital=(text:string)=>text[0].toUpperCase()+text.slice(1);

/** With everything on, files are found by name, by words inside them and by what they are about. */
export function FileResults({query,everything,places,filters,setFilters,openFolder,search}:{
  query:string;everything:boolean;places:Places;filters:NameFilters;setFilters:(value:NameFilters)=>void;openFolder:(place:string,folder:string)=>void;search:(query:string)=>void;
}) {
  const [found,setFound]=useState<Found|Matches|null>(null);
  const [counts,setCounts]=useState<Record<string,number>>({});
  const [failure,setFailure]=useState("");
  const [better,setBetter]=useState("");
  const [allFolders,setAllFolders]=useState(false);
  const [more,setMore]=useState(false);
  const [attempt,setAttempt]=useState(0);
  const [meaning,setMeaning]=useState("");
  const [progress,setProgress]=useState<Progress|null>(null);
  const control=useRef<AbortController|null>(null);
  const drawers=visible(places);
  const words=query.toLowerCase().split(/\s+/).filter(Boolean);
  const request=(offset:number)=>({query,offset,place:filters.place||undefined,group:filters.group||undefined,
    modified_from:filters.date?new Date(filters.date+"T00:00").toISOString():undefined});
  useStage({view:"away",drawers,open:filters.place||found?.items[0]?.place||drawers[0]?.id||"",cards:[]});

  useEffect(()=>{
    control.current?.abort();
    const mine=control.current=new AbortController();
    setFound(null);setFailure("");setMore(false);setBetter("");setAllFolders(false);
    if(!query.trim())return;
    const failed=(error:unknown)=>{if(!mine.signal.aborted)setFailure(message(error,"The search was interrupted. Check that Findit is still running."))};
    const accept=(value:Found|Matches)=>{
      if(mine.signal.aborted)return;
      setFound(value);
      if(!filters.place)setCounts(value.places);
    };
    if(!everything){setMeaning("");findFiles(request(0),mine.signal).then(accept).catch(failed);return()=>mine.abort()}
    // Names and words answer at once. Loading the model can take a few seconds, so its results join later.
    setMeaning("looking");
    findMatches(request(0),mine.signal).then(value=>{
      accept(value);
      return findMatches({...request(0),meaning:true},mine.signal).then(full=>{
        if(mine.signal.aborted)return;
        setMeaning(full.meaning);setBetter(full.suggestion||"");
        if(full.meaning==="ready")accept(full);
      }).catch(()=>{if(!mine.signal.aborted)setMeaning("model_error")});
    }).catch(failed);
    return()=>mine.abort();
  // A finished scan can add files, so the list is read again then.
  },[query,everything,filters.place,filters.group,filters.date,attempt,places.state]);
  useEffect(()=>{if(everything)getProgress().then(setProgress).catch(()=>{})},[everything,query]);

  async function next() {
    if(found?.next==null)return;
    const signal=control.current!.signal;
    setMore(true);
    try {
      const value=await (everything?findMatches({...request(found.next),meaning:meaning==="ready"},signal):findFiles(request(found.next),signal));
      setFound({...found,items:[...found.items,...value.items.filter(item=>!found.items.some(prior=>prior.id===item.id))],next:value.next} as Found|Matches);
    } catch(error){if(!signal.aborted)setFailure(message(error,"More results could not be loaded."))}
    finally{if(!signal.aborted)setMore(false)}
  }

  const label=(id:string)=>places.items.find(item=>item.id===id)?.label||"";
  const filtered=!!(filters.place||filters.group||filters.date);
  const unread=progress?.read.on?progress.read.total-progress.read.done:0;
  const heading=()=>{
    if(!found)return failure?"Search stopped":"Searching…";
    if(!everything)return found.total?`${plural(found.total,"file")} named like ${quoted(query)}`:`No files are named like ${quoted(query)}`;
    if(found.total)return found.total>=100?`Best matches for ${quoted(query)}`:`${plural(found.total,"file")} for ${quoted(query)}`;
    return meaning==="looking"?"Looking by meaning…":`Nothing found for ${quoted(query)}`;
  };
  return <>
    <div className="filters">
      <label className="field field--small">File type<select value={filters.group} onChange={event=>setFilters({...filters,group:event.target.value})}>
        <option value="">Any type</option>{GROUPS.map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
      <label className="field field--small">Changed after<input type="date" value={filters.date} onChange={event=>setFilters({...filters,date:event.target.value})}/></label>
      {filtered&&<Button kind="quiet" onClick={()=>setFilters(noFilters)}>Clear filters</Button>}
    </div>
    {places.state==="reading"&&<Notice>{reading(places)} More results may appear.</Notice>}
    {everything&&unread>0&&<Notice>Findit is still reading your documents. {unread.toLocaleString()} are left, so some may be missing here.</Notice>}
    {everything&&PAUSED[meaning]&&words.length>=3&&<Notice>{PAUSED[meaning]}</Notice>}
    {failure&&<Notice error action={<Button onClick={()=>setAttempt(value=>value+1)}>Try again</Button>}>{failure}</Notice>}
    <div className="results">
      <div className="tally" role="group" aria-label="Drawers">
        <Button kind="quiet" aria-pressed={!filters.place} onClick={()=>setFilters({...filters,place:""})}>All drawers</Button>
        {drawers.filter(item=>counts[item.id]||item.id===filters.place).map(item=>
          <Button key={item.id} kind="quiet" aria-pressed={filters.place===item.id} onClick={()=>setFilters({...filters,place:item.id})}>
            <span>{item.label}</span><span className="muted">{(counts[item.id]||0).toLocaleString()}</span></Button>)}
      </div>
      <div className="stack">
        <div role="status"><h2>{heading()}</h2></div>
        {better&&<p role="status">Did you mean <Button kind="quiet" className="inline" onClick={()=>search(better)}>{better}</Button>?</p>}
        {!!found?.folders.length&&<div className="panel"><p className="panel-head">Matching folders</p><ul className="rows">
          {(allFolders?found.folders:found.folders.slice(0,FEW)).map(item=><li className="row" key={item.id}><span className="row-name">
            <Button kind="quiet" onClick={()=>openFolder(item.place,item.id)}>{item.name}</Button><span className="row-path">{item.path}</span></span></li>)}
          {found.folders.length>FEW&&!allFolders&&<li className="row"><span className="row-name"><Button kind="quiet" onClick={()=>setAllFolders(true)}>Show {plural(found.folders.length-FEW,"more folder")}</Button></span></li>}</ul></div>}
        {everything&&meaning==="looking"&&!!found?.total&&<p className="muted" role="status">Also looking by meaning…</p>}
        {found&&!found.total&&!found.folders.length&&meaning!=="looking"&&<p className="muted">{everything?"Try describing the file another way, or one word you are sure about.":"Try fewer words, or part of the name."}{filtered?" Clearing the filters may help too.":""}</p>}
        {!!found?.items.length&&<ol className="hits" style={{paddingTop:22}}>{(found.items as (LocalFile&Partial<Match>)[]).map((file,i)=>{
          const only=file.why?.length===1&&file.why[0]==="meaning";
          return <li key={file.id} className={`hit hit--file${i<8?" flip":""}`} style={i<8?{animationDelay:`${120+i*70}ms`}:undefined}>
            <span className="hit-tab">{kindOf(file.ext)}, {label(file.place)}</span>
            <div className="hit-main">
              <span className="hit-title"><Name text={file.name} words={words}/></span>
              {file.passage&&<span className="hit-quote"><Marked text={file.passage.text} highlights={file.passage.highlights}/></span>}
              {file.passage&&<span className="hit-text">{capital(locationText(file.passage.location))}{only?", close in meaning":""}</span>}
              <span className="hit-text">{file.folder}{file.copies?`, and ${file.copies} more ${file.copies===1?"copy":"copies"}`:""}</span>
              <span className="hit-text">{size(file.size)}, changed {day(file.modified)}</span>
            </div>
            <div className="actions"><FileActions file={file}/></div>
          </li>;
        })}</ol>}
        {found?.next!=null&&<div className="actions"><Button onClick={()=>void next()} disabled={more}>{more?"Loading…":"Show more files"}</Button></div>}
      </div>
    </div>
  </>;
}
