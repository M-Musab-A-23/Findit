import {useEffect,useRef,useState} from "react";
import {getModels,request} from "../api/client";
import type {Answer,Citation,Collection,Hit,Location,Mode,SearchPage} from "../api/client";
import {kindOf,useStage} from "../components/Cabinet";
import {Button,Marked,Notice,locationText,message,plural,quoted} from "../components/ui";

export interface TextFilters {cid:string; format:string; source:string; date:string}
export const noTextFilters:TextFilters={cid:"",format:"",source:"",date:""};
type Preview={title:string;display:string;location:Location;hit?:string};
const FORMATS=[["pdf","PDF"],["docx","Word"],["md","Markdown"],["txt","Text"],["csv","CSV"],["html","HTML"]];
const STATES:Record<Answer["state"],string>={generated:"Answer from your documents",source_only:"Passages from your documents",
  insufficient:"There isn't enough in these documents to answer",conflict:"Your documents disagree",cancelled:"Collecting was cancelled"};

/** Searches the text inside documents the person has added. */
export function TextResults({query,collections,filters,setFilters,navigate}:{
  query:string;collections:Collection[];filters:TextFilters;setFilters:(value:TextFilters)=>void;navigate:(path:string)=>void;
}) {
  const [page,setPage]=useState<SearchPage|null>(null);
  const [cursors,setCursors]=useState<string[]>([]);
  const [failure,setFailure]=useState("");
  const [panelFailure,setPanelFailure]=useState("");
  const [answer,setAnswer]=useState<Answer|null>(null);
  const [collecting,setCollecting]=useState("");
  const [preview,setPreview]=useState<Preview|null>(null);
  const [copied,setCopied]=useState(false);
  const [source,setSource]=useState(filters.source);
  const [mode,setMode]=useState<Mode>("keyword");
  const [meaning,setMeaning]=useState(false);
  const [attempt,setAttempt]=useState(0);
  const evidence=useRef(0);
  const invoker=useRef<HTMLElement|null>(null);
  const panel=useRef<HTMLElement|null>(null);
  const arriving=useRef(false);
  const chosen=collections.find(item=>item.cid===filters.cid)||collections[0];
  const cid=chosen?.cid||"", cursor=cursors.at(-1);
  useStage({view:"away",drawers:collections.map(item=>({id:item.cid,label:item.name})),open:cid,cards:[]});

  useEffect(()=>{getModels().then(value=>setMeaning(value.embedding.state==="ready")).catch(()=>{})},[]);
  useEffect(()=>setCursors([]),[query,cid,filters.format,filters.source,filters.date,mode]);
  useEffect(()=>{
    // Old results never stay on screen under a different query or an error.
    evidence.current++;setPage(null);setFailure("");setPanelFailure("");setPreview(null);setAnswer(null);setCopied(false);
    if(!query.trim()||!cid)return;
    const control=new AbortController();
    request<SearchPage>("/search",{method:"POST",signal:control.signal,body:JSON.stringify({
      query,collection_ids:[cid],mode,top_k:10,cursor:cursor||null,
      filters:{formats:filters.format?[filters.format]:[],sources:filters.source?[filters.source]:[],
        added_from:filters.date?new Date(filters.date+"T00:00").toISOString():null},
    })}).then(value=>{
      setPage(value);
      if(value.items[0])void read(value.items[0],value,false);
    }).catch(error=>{if(!control.signal.aborted)setFailure(message(error,"The search was interrupted. Check that Findit is still running."))});
    return()=>control.abort();
  },[query,cid,filters.format,filters.source,filters.date,mode,cursor,attempt]);

  // Focus moves in the same step that shows the passage, so Escape works at once.
  useEffect(()=>{if(arriving.current){arriving.current=false;panel.current?.focus()}},[preview,answer]);

  async function show(anchor:Pick<Citation,"chunk_id"|"gid"|"version"|"title">,focus:boolean) {
    if(focus)invoker.current=document.activeElement as HTMLElement|null;
    setPanelFailure("");setCopied(false);
    const mine=++evidence.current;
    try {
      const value=await request<{display:string;location:Location}>(`/chunks/${anchor.chunk_id}?gid=${anchor.gid}&version=${anchor.version}`);
      if(evidence.current!==mine)return;
      arriving.current=focus;setPreview({...value,title:anchor.title,hit:anchor.chunk_id});
    } catch(error){if(evidence.current===mine)setPanelFailure(message(error,"This passage could not be opened."))}
  }
  const read=(hit:Hit,from:SearchPage,focus:boolean)=>show({...hit,gid:from.generations[hit.cid]},focus);

  async function collect() {
    if(!page)return;
    invoker.current=null;setPanelFailure("");
    const id=crypto.randomUUID(), mine=++evidence.current;
    setCollecting(id);
    try {
      const value=await request<Answer>("/answers",{method:"POST",headers:{"X-Request-ID":id},
        body:JSON.stringify({search_id:page.search_id,style:"brief"})});
      if(evidence.current===mine){arriving.current=true;setPreview(null);setAnswer(value)}
    } catch(error){if(evidence.current===mine)setPanelFailure(message(error,"The passages could not be collected."))}
    finally{setCollecting(current=>current===id?"":current)}
  }
  function back(){evidence.current++;setPreview(null);setCopied(false);
    const target=invoker.current;requestAnimationFrame(()=>(target?.isConnected?target:panel.current)?.focus())}

  if(!collections.length)return <Notice action={<Button kind="primary" onClick={()=>navigate("/collections")}>Add documents</Button>}>
    To search the text inside files, add them to Documents first. Findit then keeps a private copy to read from.</Notice>;
  const filtered=!!(filters.format||filters.source||filters.date);
  return <>
    <form className="filters" onSubmit={event=>{event.preventDefault();setFilters({...filters,source:source.trim()})}}>
      <label className="field field--small">Collection<select value={cid} onChange={event=>setFilters({...filters,cid:event.target.value})}>
        {collections.map(item=><option key={item.cid} value={item.cid}>{item.name}</option>)}</select></label>
      <label className="field field--small">File type<select value={filters.format} onChange={event=>setFilters({...filters,format:event.target.value})}>
        <option value="">Any type</option>{FORMATS.map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
      <label className="field field--small">Added after<input type="date" value={filters.date} onChange={event=>setFilters({...filters,date:event.target.value})}/></label>
      <label className="field field--small">File name contains<input value={source} maxLength={120} onChange={event=>setSource(event.target.value)}/></label>
      {source.trim()!==filters.source&&<Button type="submit">Apply name</Button>}
      {filtered&&<Button kind="quiet" onClick={()=>{setSource("");setFilters({...noTextFilters,cid})}}>Clear filters</Button>}
      {meaning&&<label className="field field--small">Match by<select value={mode} onChange={event=>setMode(event.target.value as Mode)}>
        <option value="keyword">Words</option><option value="semantic">Meaning</option><option value="hybrid">Both</option></select></label>}
    </form>
    {failure&&<Notice error action={<Button onClick={()=>setAttempt(value=>value+1)}>Try again</Button>}>{failure}</Notice>}
    <div className="results results--text" aria-busy={!page&&!failure}>
      <div className="stack">
        <div role="status"><h2>{page?(page.total?`${plural(page.total,"document")} ${page.total===1?"mentions":"mention"} ${quoted(query)}`:`Nothing in ${chosen?.name} mentions ${quoted(query)}`):
          failure?"Search stopped":query.trim()?"Searching…":"Type something to search for"}</h2></div>
        {page&&!page.total&&<p className="muted">Try fewer or different words{filtered?", or clear the filters":""}.</p>}
        {!!page?.items.length&&<ol className="hits" style={{paddingTop:22}} start={(cursors.length)*10+1}>{page.items.map((hit,i)=>{
          const on=preview?.hit===hit.chunk_id;
          return <li key={hit.did} className={`hit flip${on?" hit--on":""}`} style={{animationDelay:`${120+i*70}ms`}}>
            <span className="hit-tab">{kindOf(hit.format)}, {locationText(hit.location)}</span>
            <button type="button" className="hit-main" aria-pressed={on} onClick={()=>void read(hit,page,true)}>
              <span className="hit-title">{hit.title}</span><span className="hit-text"><Marked text={hit.snippet} highlights={hit.highlights}/></span>
            </button></li>;
        })}</ol>}
        {page&&(!!cursors.length||page.next_cursor)&&<div className="actions">
          {!!cursors.length&&<Button onClick={()=>setCursors(cursors.slice(0,-1))}>Previous documents</Button>}
          {page.next_cursor&&<Button onClick={()=>setCursors([...cursors,page.next_cursor!])}>Next documents</Button>}</div>}
      </div>
      {(!!page?.items.length||panelFailure)&&<aside className="panel panel--padded stack" aria-label="Passage" ref={panel} tabIndex={-1}
        onKeyDown={event=>{if(event.key==="Escape"&&preview)back()}}>
        {panelFailure&&<Notice error>{panelFailure}</Notice>}
        {preview?<><div><h2>{preview.title}</h2><p className="muted">From {locationText(preview.location)}</p></div>
          <p className="passage">{preview.display}</p>
          <div className="actions">
            {answer?<Button onClick={back}>Back to passages</Button>:<Button kind="primary" onClick={()=>void collect()} disabled={!!collecting}>{collecting?"Collecting…":"Collect passages"}</Button>}
            <Button onClick={()=>navigator.clipboard.writeText(preview.display).then(()=>setCopied(true)).catch(()=>setPanelFailure("The passage could not be copied."))}>Copy passage</Button>
            {collecting&&<Button kind="quiet" onClick={()=>void request(`/answers/${collecting}/cancel`,{method:"POST",body:"{}"}).catch(()=>{})}>Cancel</Button>}
          </div>{copied&&<p className="toast" role="status">Passage copied</p>}</>:
        answer?<><h2>{STATES[answer.state]}</h2>
          {answer.claims.map((claim,i)=><p key={i}>{claim.text}</p>)}
          {answer.citations.map(item=><div key={item.id}><Button kind="quiet" onClick={()=>void show(item,true)}>{item.title}, {locationText(item.location)}</Button>
            <p>{item.excerpt}</p></div>)}</>:!panelFailure&&<p className="muted">Opening the first passage…</p>}
      </aside>}
    </div>
  </>;
}
