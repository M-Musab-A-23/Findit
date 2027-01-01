import {useEffect,useRef,useState} from "react";
import type {FormEvent} from "react";
import {documentList,getJob,jobList,mutate} from "../api/client";
import type {Collection,Job,LibraryDocument} from "../api/client";
import {kindOf,useStage} from "../components/Cabinet";
import type {Card} from "../components/Cabinet";
import {Button,Confirm,Notice,day,message,plural,size} from "../components/ui";

type Navigation=(url:string)=>void;
const FORMATS=["pdf","docx","md","txt","csv","html"];
const MIME:Record<string,string>={
  pdf:"application/pdf",docx:"application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  md:"text/markdown",txt:"text/plain",csv:"text/csv",html:"text/html",
};
const ext=(name:string)=>name.split(".").pop()?.toLowerCase()||"";
const asDrawers=(items:Collection[])=>items.map(item=>({id:item.cid,label:item.name}));
const DOWN="Findit is not responding. Check that it is still running.";
const pause=(ms:number)=>new Promise(done=>setTimeout(done,ms));

export const finished=(state:string)=>["succeeded","partial","failed","cancelled"].includes(state);

const REASONS:Record<string,string>={
  no_text:"This file has no text to search. It may be a scan or only pictures.",
  unsupported_format:"Findit can't read this kind of file.",
  mime_mismatch:"The contents don't match the file's extension.",
  upload_limit:"The file is larger than 10 MB.",
  output_limit:"The file has more text than Findit can hold for one document.",
  bad_encoding:"The text uses an encoding Findit can't read. Save it as UTF-8 and try again.",
  binary_input:"This isn't a text file, even though its name says so.",
  unsafe_archive:"The file is damaged or packed in an unsafe way.",
  malformed:"The file is damaged, or it isn't laid out the way its type needs.",
  empty:"The file is empty.",
  encrypted:"The file is locked with a password. Save an unlocked copy and try again.",
  document_too_long:"The document is too long for Findit.",
  disk_reserve:"There isn't enough free disk space.",
  format_not_allowed:"This collection doesn't accept this kind of file.",
  parser_timeout:"Reading took too long, so Findit stopped.",
  parser_isolation_unavailable:"The protected reader isn't available. It needs Ubuntu under WSL on this laptop.",
  malformed_worker_response:"The reader stopped unexpectedly. Try this file again.",
  worker_interrupted:"Findit closed while this was running. Try again.",
  staged_bytes_changed:"The copied file changed while it was being read. Try again.",
};
const reason=(code:string|null)=>code?REASONS[code]||"This file could not be read. It may be damaged.":"";
const OUTCOMES:Record<string,string>={added:"Added",updated:"Updated",duplicate:"Already here",skipped:"Skipped",failed:"Not added",cancelled:"Cancelled",pending:"Waiting"};

function headline(job:Job) {
  const total=job.counts.total, kept=job.counts.added+job.counts.updated+job.counts.duplicate;
  if(job.kind==="import"){
    if(!finished(job.state))return `Adding ${plural(total,"file")}`;
    if(job.state==="cancelled")return "Adding files was cancelled";
    return kept===total?`${plural(total,"file")} added`:kept?`${kept} of ${plural(total,"file")} added`:"No files were added";
  }
  const [doing,done]=job.kind==="purge"?["Deleting","Deleted"]:["Rebuilding the search list","Search list rebuilt"];
  return !finished(job.state)?doing:job.state==="succeeded"?done:job.state==="cancelled"?`${doing} was cancelled`:`${doing} didn't finish`;
}

export function Documents({collections,cid,navigate,choose,reload}:{
  collections:Collection[];cid:string;navigate:Navigation;choose:(cid:string)=>void;reload:()=>Promise<void>;
}) {
  const open=collections.find(item=>item.cid===cid)||collections[0];
  const id=open?.cid||"";
  const [items,setItems]=useState<LibraryDocument[]>([]);
  const [next,setNext]=useState<string|null>(null);
  const [hover,setHover]=useState("");
  const [name,setName]=useState("");
  const [creating,setCreating]=useState(false);
  const [busy,setBusy]=useState("");
  const [error,setError]=useState("");
  const [note,setNote]=useState("");
  const [asking,setAsking]=useState<LibraryDocument|"collection"|"rebuild"|null>(null);
  const live=useRef(true);
  useEffect(()=>{live.current=true;return()=>{live.current=false}},[]);
  useEffect(()=>{
    let mine=true;
    setItems([]);setNext(null);setHover("");
    if(id)documentList(id).then(value=>{if(mine){setItems(value.items);setNext(value.next_cursor)}}).catch(e=>{if(mine)setError(message(e,DOWN))});
    return()=>{mine=false};
  },[id,open?.epoch,open?.gid]);
  useStage({view:"drawers",drawers:asDrawers(collections),open:id,hover,onOpen:choose,onHover:setHover,
    cards:items.slice(0,8).map(item=>({id:item.did,name:item.title,kind:kindOf(item.format)}))});

  async function create(event:FormEvent) {
    event.preventDefault();setBusy("new");setError("");
    try {
      const item=await mutate<Collection>("/collections","POST",{name:name.trim(),visibility:"private",allowed_types:FORMATS});
      await reload();navigate(`/collections/${item.cid}/import`);
    } catch(e){setError(message(e,DOWN))}
    finally{if(live.current)setBusy("")}
  }
  async function more() {
    try{const value=await documentList(id,next);setItems([...items,...value.items]);setNext(value.next_cursor)}
    catch(e){setError(message(e,DOWN))}
  }
  async function confirm() {
    if(!asking||!open)return;
    setBusy("job");setError("");setNote("");
    const what=asking;
    try {
      let job=typeof what==="object"?await mutate<Job>(`/documents/${what.did}`,"DELETE",undefined,String(what.version)):
        what==="collection"?await mutate<Job>(`/collections/${id}`,"DELETE",undefined,String(open.epoch)):
        await mutate<Job>(`/collections/${id}/index`,"POST",{operation:"rebuild",base_gid:open.gid,require_vectors:false});
      setAsking(null);
      if(what!=="rebuild")await reload();
      for(let tries=0;tries<240&&live.current&&!(job.state&&finished(job.state));tries++){
        await pause(500);
        job=await getJob(job.job_id).catch(()=>job);
      }
      if(!live.current)return;
      await reload();
      setNote(typeof what==="object"?`${what.title} was deleted from Findit.`:what==="collection"?`${open.name} was deleted from Findit.`:job.state==="succeeded"?"The search list was rebuilt.":"The search list could not be rebuilt. The previous one still works.");
    } catch(e){setAsking(null);setError(message(e,DOWN))}
    finally{if(live.current)setBusy("")}
  }
  return <section className="page half stack">
    <h1>Documents</h1>
    <p className="muted">Files you add here can be searched by the text inside them. Findit keeps its own private copy.</p>
    {!collections.length&&<div className="stack">
      <p>Search and Drawers already cover the files on this laptop. Add files here when you want to:</p>
      <ul className="steps">
        <li>search only a few files, such as the papers for one assignment</li>
        <li>find an exact phrase by putting it in double quotes</li>
        <li>collect passages with their page, to use in your own work</li>
      </ul>
      <p className="muted">Your original files stay where they are. Adding files needs Ubuntu (WSL) on this laptop.</p></div>}
    {collections.length>0&&<label className="field">Open collection<select value={id} onChange={event=>choose(event.target.value)}>
      {collections.map(item=><option key={item.cid} value={item.cid}>{item.name}</option>)}</select></label>}
    <div className="actions">
      {open&&<Button kind="primary" onClick={()=>navigate(`/collections/${id}/import`)}>Add files</Button>}
      <Button kind={open?"plain":"primary"} aria-expanded={creating} onClick={()=>setCreating(value=>!value)}>New collection</Button>
      <Button kind="quiet" onClick={()=>navigate("/jobs")}>History</Button>
    </div>
    {creating&&<form className="filters" onSubmit={create}><label className="field grow">Collection name
      <input autoFocus maxLength={80} required value={name} onChange={event=>setName(event.target.value)}/></label>
      <Button type="submit" kind="primary" disabled={!!busy||!name.trim()}>Create collection</Button></form>}
    {error&&<Notice error>{error}</Notice>}
    {note&&<p className="toast" role="status">{note}</p>}
    {busy==="job"&&<p role="status" className="strong">Working…</p>}
    {open&&<div className="panel">
      <p className="panel-head">{open.name}, {plural(open.docs,"document")}</p>
      <ul className="rows">{items.map(item=><li key={item.did} className={`row${hover===item.did?" row--on":""}`} onMouseEnter={()=>setHover(item.did)} onMouseLeave={()=>setHover("")}>
        <span className="row-name">{item.title}</span><span className="row-side">{size(item.bytes)}</span>
        <Button kind="danger" aria-label={`Delete ${item.title}`} disabled={!!busy} onClick={()=>setAsking(item)}>Delete</Button></li>)}</ul>
      {!items.length&&!open.docs&&<p className="panel-head">No documents yet. Add some to search their text.</p>}
    </div>}
    {next&&<div className="actions"><Button onClick={()=>void more()}>Show more documents</Button></div>}
    {open&&<div className="actions"><Button kind="quiet" disabled={!!busy||!open.gid} onClick={()=>setAsking("rebuild")}>Rebuild search list</Button>
      <Button kind="danger" disabled={!!busy} onClick={()=>setAsking("collection")}>Delete collection</Button></div>}
    {asking&&open&&<Confirm busy={busy==="job"} danger={asking!=="rebuild"} confirm={()=>void confirm()} cancel={()=>setAsking(null)}
      title={typeof asking==="object"?`Delete ${asking.title}?`:asking==="collection"?`Delete ${open.name}?`:"Rebuild the search list?"}
      action={typeof asking==="object"?"Delete document":asking==="collection"?"Delete collection":"Rebuild list"}>
      {asking==="rebuild"?"Search keeps working while Findit builds a new list from its copies.":
        `Findit removes its private ${typeof asking==="object"?"copy":"copies"}. ${typeof asking==="object"?"Your original file stays":"Your original files stay"} where ${typeof asking==="object"?"it is":"they are"}.`}
    </Confirm>}
  </section>;
}

export function ImportFiles({collection,collections,navigate,retryOf}:{collection?:Collection;collections:Collection[];navigate:Navigation;retryOf?:string}) {
  const [files,setFiles]=useState<File[]>([]);
  const [rights,setRights]=useState(false);
  const [source,setSource]=useState("owner");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [drag,setDrag]=useState(false);
  const chooser=useRef<HTMLInputElement|null>(null);
  useStage({view:"add",drawers:asDrawers(collections),open:collection?.cid||"",
    cards:files.slice(0,6).map((file,i)=>({id:String(i),name:file.name,kind:kindOf(ext(file.name)),waiting:true}))});
  if(!collection)return <section className="page half stack"><h1>Add files</h1>
    <Notice action={<Button onClick={()=>navigate("/collections")}>Open documents</Button>}>This collection is no longer available.</Notice></section>;
  function select(list:FileList|null) {
    if(!list?.length)return;
    const next=Array.from(list), odd=next.find(file=>!MIME[ext(file.name)]), big=next.find(file=>file.size>10*1048576);
    setFiles([]);
    if(next.length>20)return setError("Add up to 20 files at a time.");
    if(odd)return setError(`Findit can't read ${odd.name}. It reads PDF, Word, Markdown, text, CSV and HTML files.`);
    if(big)return setError(`${big.name} is larger than 10 MB.`);
    if(next.reduce((sum,file)=>sum+file.size,0)>40*1048576)return setError("These files are larger than 40 MB together. Add them in smaller groups.");
    setError("");setFiles(next);
  }
  async function send(event:FormEvent) {
    event.preventDefault();if(!rights||!files.length||!collection)return;
    setBusy(true);setError("");
    const form=new FormData();
    for(const file of files)form.append("files",new File([file],file.name,{type:MIME[ext(file.name)]}),file.name);
    form.append("metadata",JSON.stringify({rights_basis:source,confirmed:true,source_ids:files.map(()=>null),retry_of:retryOf||null}));
    try{const job=await mutate<Job>(`/collections/${collection.cid}/imports`,"POST",form);navigate(`/jobs/${job.job_id}`)}
    catch(e){setError(message(e,DOWN));setBusy(false)}
  }
  return <section className="page half"><form className="stack" onSubmit={send}>
    <h1>Add files to {collection.name}</h1>
    <div className="dropzone" data-dragging={drag} onDragOver={event=>{event.preventDefault();setDrag(true)}}
      onDragLeave={()=>setDrag(false)} onDrop={event=>{event.preventDefault();setDrag(false);select(event.dataTransfer.files)}}>
      <p className="strong">Drop files here, or choose them.</p>
      <p className="muted">PDF, Word, Markdown, text, CSV or HTML. Up to 20 files, 10 MB each.</p>
      <input hidden ref={chooser} type="file" multiple accept={FORMATS.map(item=>"."+item).join()} onChange={event=>{select(event.target.files);event.target.value=""}}/>
      <Button onClick={()=>chooser.current?.click()} disabled={busy}>Choose files</Button>
    </div>
    {error&&<Notice error>{error}</Notice>}
    {files.length>0&&<div className="panel"><p className="panel-head" role="status">{plural(files.length,"file")} chosen, {size(files.reduce((sum,file)=>sum+file.size,0))}</p>
      <ul className="rows">{files.map((file,i)=><li className="row" key={i}><span className="row-name">{file.name}</span><span className="row-side">{size(file.size)}</span></li>)}</ul></div>}
    <label className="field">Why you can use these files<select value={source} onChange={event=>setSource(event.target.value)}>
      <option value="owner">They are mine</option><option value="permission">I have permission</option><option value="license">Their license allows it</option></select></label>
    <label className="checkbox"><input type="checkbox" checked={rights} onChange={event=>setRights(event.target.checked)}/>I confirm that I may add these files to Findit.</label>
    <div className="actions"><Button type="submit" kind="primary" disabled={busy||!rights||!files.length}>{busy?"Adding…":"Add files"}</Button>
      <Button kind="quiet" onClick={()=>navigate("/collections")} disabled={busy}>Cancel</Button></div>
  </form></section>;
}

export function JobPage({id,collections,navigate,reload}:{id:string;collections:Collection[];navigate:Navigation;reload:()=>Promise<void>}) {
  const [job,setJob]=useState<Job|null>(null);
  const [error,setError]=useState("");
  const [lost,setLost]=useState(false);
  const [refresh,setRefresh]=useState(0);
  const known=useRef(false);
  useEffect(()=>{
    let active=true, timer=0;
    const poll=()=>void getJob(id).then(value=>{
      if(!active)return;
      known.current=true;setJob(value);setLost(false);setError("");
      if(finished(value.state))void reload();else timer=window.setTimeout(poll,800);
    }).catch(e=>{
      if(!active)return;
      // One dropped request must not freeze the page, so known jobs keep being checked.
      if(known.current){setLost(true);timer=window.setTimeout(poll,2500)}else setError(message(e,DOWN));
    });
    poll();return()=>{active=false;window.clearTimeout(timer)};
  },[id,reload,refresh]);
  const items=job?.items||[], done=!!job&&finished(job.state);
  const label=(item:{name:string|null;item_no:number})=>item.name||`File ${item.item_no+1}`;
  const cards:Card[]=job?.kind==="import"?items.slice(0,8).map(item=>({id:String(item.item_no),name:label(item),kind:kindOf(ext(label(item))),
    bad:item.outcome==="failed",waiting:item.outcome==="pending"&&!done,up:false})):[];
  useStage({view:"add",drawers:asDrawers(collections),open:job?.cid||"",cards});
  if(!job)return <section className="page half stack"><h1>{error?"This isn't available":"Opening…"}</h1>
    {error&&<Notice error action={<Button onClick={()=>setRefresh(value=>value+1)}>Try again</Button>}>{error}</Notice>}</section>;
  async function cancel(){
    try{await mutate(`/jobs/${id}/cancel`,"POST",{});setRefresh(value=>value+1)}catch(e){setError(message(e,DOWN))}
  }
  const failed=job.counts.failed>0||job.state==="failed";
  return <section className="page half stack">
    <h1>{headline(job)}</h1>
    <p className="muted lead" role="status">{lost?"Findit stopped answering. Trying again…":!done?"You can keep searching while this finishes.":
      job.kind!=="import"?"":failed?(job.state==="failed"?"Nothing in this collection changed.":"You can search the new files now. Some files need your attention."):job.state==="cancelled"?"":"You can search them now."}</p>
    {!done&&<progress aria-label={headline(job)} max={Math.max(1,job.counts.total)} value={job.counts.total-job.counts.pending}/>}
    {!!items.length&&<div className="panel"><ul className="rows">{items.map(item=><li className="row row--block" key={item.item_no}>
      <span className="row-name">{label(item)}</span><span className="strong" style={item.outcome==="failed"?{color:"var(--bad)"}:undefined}>{OUTCOMES[item.outcome]||item.outcome}</span>
      {item.safe_code&&<span className="row-why">{reason(item.safe_code)}</span>}</li>)}</ul></div>}
    {error&&<Notice error>{error}</Notice>}
    <div className="actions">
      {done?<Button kind="primary" onClick={()=>navigate("/collections?open="+job.cid)}>Open documents</Button>:
        <Button onClick={()=>void cancel()} disabled={job.cancel_requested}>{job.cancel_requested?"Cancelling…":"Cancel"}</Button>}
      {done&&failed&&job.kind==="import"&&<Button onClick={()=>navigate(`/collections/${job.cid}/import?retry=${job.job_id}`)}>Choose files again</Button>}
    </div>
  </section>;
}

export function JobsPage({collections,navigate}:{collections:Collection[];navigate:Navigation}) {
  const [items,setItems]=useState<Job[]|null>(null);
  const [next,setNext]=useState<string|null>(null);
  const [error,setError]=useState("");
  const load=(cursor?:string)=>{setError("");void jobList(cursor).then(data=>{setItems(prior=>cursor?[...prior||[],...data.items]:data.items);setNext(data.next_cursor)}).catch(e=>setError(message(e,DOWN)))};
  useEffect(()=>load(),[]);
  useStage({view:"drawers",drawers:asDrawers(collections),open:"",cards:[]});
  const name=(cid:string)=>collections.find(item=>item.cid===cid)?.name||"Deleted collection";
  return <section className="page half stack"><h1>History</h1>
    <p className="muted">What Findit has added, rebuilt and deleted in Documents.</p>
    {error&&<Notice error action={<Button onClick={()=>load()}>Try again</Button>}>{error}</Notice>}
    {!items&&!error&&<p role="status">Loading…</p>}
    {items?.length===0&&<Notice action={<Button onClick={()=>navigate("/collections")}>Open documents</Button>}>Nothing has happened yet.</Notice>}
    {!!items?.length&&<div className="panel"><ul className="rows">{items.map(job=><li className="row" key={job.job_id}><span className="row-name">
      <Button kind="quiet" onClick={()=>navigate(`/jobs/${job.job_id}`)}>{headline(job)}</Button></span><span className="row-side">{name(job.cid)}</span></li>)}</ul></div>}
    {next&&<div className="actions"><Button onClick={()=>load(next)}>Show older entries</Button></div>}
  </section>;
}
