import {useEffect,useState} from "react";
import type {FormEvent} from "react";
import {addPlace,chooseReading,getProgress,getRuns,quit,request,scanPlaces,showPlace} from "../api/client";
import type {EvalDetail,EvalRun,Places,Progress} from "../api/client";
import {useStage} from "../components/Cabinet";
import {LANGUAGES,canListen,setVoice,voice} from "../components/Microphone";
import {Button,Notice,message,plural,size} from "../components/ui";
import {reading} from "./Home";

const DOWN="Findit is not responding. Check that it is still running.";

const SKIPPED:Record<string,string>={
  cloud_only:"only in OneDrive's cloud, so not downloaded",no_text:"with no text, such as scans",encrypted:"locked with a password",
  malformed:"damaged or unusual",too_slow:"too slow to read",too_large:"too large",empty:"empty",boilerplate:"license and notice files",
};
const MEANING:Record<string,string>={
  starting:"Starting.",ready:"",no_service:"Paused because Ollama isn't running.",
  no_model:"The nomic-embed-text model isn't installed in Ollama.",model_error:"The model isn't responding. Findit will try again.",
};

function Reading() {
  const [progress,setProgress]=useState<Progress|null>(null);
  const [error,setError]=useState("");
  const [language,setLanguage]=useState(voice);
  const load=()=>getProgress().then(value=>{setProgress(value);setError("")}).catch(e=>setError(message(e,DOWN)));
  useEffect(()=>{void load();const timer=window.setInterval(()=>void load(),2500);return()=>window.clearInterval(timer)},[]);
  const choose=(name:"read"|"meaning"|"less_memory",on:boolean)=>{
    setProgress(prior=>prior&&(name==="less_memory"?{...prior,meaning:{...prior.meaning,less_memory:on}}:{...prior,[name]:{...prior[name],on}}));
    void chooseReading(name,on).then(load).catch(e=>setError(message(e,DOWN)));
  };
  const read=progress?.read, meaning=progress?.meaning;
  const skipped=Object.entries(read?.skipped||{}).sort((a,b)=>b[1]-a[1]);
  const other=skipped.filter(([code])=>!SKIPPED[code]).reduce((sum,[,count])=>sum+count,0);
  return <><h2>Contents</h2>
    {error&&<Notice error>{error}</Notice>}
    {read&&meaning&&<>
      <label className="checkbox"><input type="checkbox" checked={read.on} onChange={event=>choose("read",event.target.checked)}/>
        <span><span className="strong">Read the text inside documents</span><br/><span className="muted">PDF, Word, PowerPoint, Excel, text, Markdown, CSV and web pages.</span></span></label>
      {read.on&&<><progress aria-label="Documents read" max={Math.max(1,read.total)} value={read.done}/>
        <p>{read.done<read.total?`${read.done.toLocaleString()} of ${plural(read.total,"document")} read.`:`${plural(read.searchable,"document")} can be searched by what is inside.`}</p>
        {skipped.length>0&&<details><summary>{plural(skipped.reduce((sum,[,count])=>sum+count,0),"file")} can only be found by name</summary>
          <ul>{skipped.filter(([code])=>SKIPPED[code]).map(([code,count])=><li key={code}>{count.toLocaleString()} {SKIPPED[code]}</li>)}
            {other>0&&<li>{other.toLocaleString()} for other reasons</li>}</ul>
          {!!read.skipped.cloud_only&&<p className="muted">To search inside files that are only in the cloud, right-click their folder in File Explorer and choose Always keep on this device.</p>}</details>}</>}
      <label className="checkbox"><input type="checkbox" checked={meaning.on} disabled={!read.on} onChange={event=>choose("meaning",event.target.checked)}/>
        <span><span className="strong">Search by meaning</span><br/><span className="muted">Finds a file from a description of it, using the Ollama model on this laptop.</span></span></label>
      {read.on&&meaning.on&&meaning.state==="low_memory"&&meaning.done<meaning.total&&
        <p className="strong">Paused. The laptop has {size(meaning.free)} of memory free and the model waits for {size(meaning.needed)}. Closing some apps helps.</p>}
      {read.on&&meaning.on&&<label className="checkbox"><input type="checkbox" checked={meaning.less_memory} onChange={event=>choose("less_memory",event.target.checked)}/>
        <span><span className="strong">Start with less free memory</span><br/><span className="muted">Lets the model load with 1 GB free instead of 2 GB. Other apps may slow down while it works.</span></span></label>}
      {read.on&&meaning.on&&<p>{MEANING[meaning.state]?MEANING[meaning.state]+" ":""}{meaning.done<meaning.total||!meaning.total?`${meaning.done.toLocaleString()} of ${plural(meaning.total,"document")} prepared.`:"Ready."}</p>}</>}
    <h2>Voice</h2>
    {canListen()?<label className="field">Language you speak<select value={language} onChange={event=>{setLanguage(event.target.value);setVoice(event.target.value)}}>
      {LANGUAGES.map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>:
      <p className="muted">This browser can't recognise speech on the laptop itself. Findit doesn't use online recognition. Open Findit in an up-to-date Chrome for voice search.</p>}
  </>;
}

function Close() {
  const [state,setState]=useState<"open"|"closing"|"closed">("open");
  const [error,setError]=useState("");
  if(state==="closed")return <><h2>Close Findit</h2><p role="status">Findit is closed. You can close this window.</p></>;
  return <><h2>Close Findit</h2>
    <p className="muted">Findit keeps preparing your documents in the background after you close its window. This stops it completely.</p>
    {error&&<Notice error>{error}</Notice>}
    <div className="actions"><Button disabled={state==="closing"} onClick={()=>{
      setState("closing");setError("");
      void quit().then(()=>setState("closed")).catch(e=>{setState("open");setError(message(e,DOWN))})}}>{state==="closing"?"Closing…":"Close Findit"}</Button></div></>;
}

export function Settings({places,refresh,navigate}:{places:Places;refresh:()=>Promise<void>;navigate:(path:string)=>void}) {
  const [path,setPath]=useState("");
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  useStage({view:"away",drawers:[],open:"",cards:[]});
  async function run(action:()=>Promise<unknown>) {
    setBusy(true);setError("");
    try{await action();await refresh()}catch(e){setError(message(e,DOWN))}finally{setBusy(false)}
  }
  const checked=places.items.map(item=>item.scanned_at||"").sort().at(-1);
  return <section className="page wide stack">
    <h1>Settings</h1>
    <div className="results results--text">
      <div className="stack">
        <h2>Drawers</h2>
        <p className="muted">Findit searches these places. Hiding a drawer also removes what Findit knows about it.</p>
        {places.items.length>0&&<div className="panel"><ul className="rows">{places.items.map(item=><li className="row row--block" key={item.id}>
          <span className="row-name">{item.label}</span>
          <span className="row-side">{item.hidden?"Hidden":item.state==="missing"?"Not connected":item.state==="failed"?"Couldn't be read":plural(item.files,"file")}</span>
          <Button kind="quiet" disabled={busy} aria-label={`${item.hidden?"Show":"Hide"} ${item.label}`} onClick={()=>void run(()=>showPlace(item.id,item.hidden))}>{item.hidden?"Show":"Hide"}</Button>
          <span className="row-why">{item.path}{item.unread&&!item.hidden?`. ${plural(item.unread,"folder or file")} couldn't be read.`:""}</span></li>)}</ul></div>}
        <form className="filters" onSubmit={(event:FormEvent)=>{event.preventDefault();void run(()=>addPlace(path).then(()=>setPath("")))}}>
          <label className="field grow">Add a folder as a drawer<input value={path} maxLength={1000} placeholder="D:\VAR Labs" onChange={event=>setPath(event.target.value)}/></label>
          <Button type="submit" disabled={busy||!path.trim()}>Add drawer</Button></form>
        {error&&<Notice error>{error}</Notice>}
        <div className="actions"><Button kind="primary" disabled={busy||places.state==="reading"} onClick={()=>void run(scanPlaces)}>
          {places.items.length?"Check the laptop again":"Look through this laptop"}</Button></div>
        <p className="muted" role="status">{places.state==="reading"?reading(places):checked?`Last checked ${new Date(checked).toLocaleString()}.`:"The laptop hasn't been checked yet."}</p>
      </div>
      <div className="stack">
        <Reading/>
        <h2>Privacy</h2><p>Everything Findit knows stays on this laptop. Files are read here and never changed. Findit itself doesn't connect to the internet. Voice search downloads Chrome's speech pack once.</p>
        <Close/>
      </div>
    </div>
  </section>;
}

export function Evaluation() {
  const [runs,setRuns]=useState<EvalRun[]|null>(null);
  const [selected,setSelected]=useState("");
  const [category,setCategory]=useState("");
  const [detail,setDetail]=useState<EvalDetail|null>(null);
  const [error,setError]=useState("");
  useStage({view:"away",drawers:[],open:"",cards:[]});
  useEffect(()=>{void getRuns().then(value=>{setRuns(value.items);setSelected(value.items[0]?.run_id||"")}).catch(e=>setError(message(e,DOWN)))},[]);
  useEffect(()=>{
    setDetail(null);
    if(!selected)return;
    const control=new AbortController();
    request<EvalDetail>(`/evaluations/${selected}${category?"?category="+encodeURIComponent(category):""}`,{signal:control.signal})
      .then(setDetail).catch(e=>{if(!control.signal.aborted)setError(message(e,DOWN))});
    return()=>control.abort();
  },[selected,category]);
  return <section className="page wide stack"><h1>Search quality</h1>
    {error&&<Notice error>{error}</Notice>}
    {!runs&&!error&&<p role="status">Loading…</p>}
    {runs?.length===0&&<Notice>No test results are available.</Notice>}
    {!!runs?.length&&<div className="filters"><label className="field field--small">Test run<select value={selected} onChange={event=>setSelected(event.target.value)}>
      {runs.map(run=><option key={run.run_id} value={run.run_id}>{run.run_id}</option>)}</select></label>
      <label className="field field--small">Kind of question<select value={category} onChange={event=>setCategory(event.target.value)}><option value="">All</option>
        {["phrase","paraphrase","code","research","comparison","filter","ambiguous","spelling","long"].map(item=><option key={item}>{item}</option>)}</select></label></div>}
    {detail&&<><p>{plural(detail.query_count,"question")}. {detail.kind==="fixture"&&"This is a small made-up test set, so the numbers only show changes between versions."}</p>
      <div className="table-scroll panel"><table><caption className="visually-hidden">Test results</caption><thead><tr><th scope="col">Method</th><th scope="col">nDCG@10</th><th scope="col">p95 time</th><th scope="col">Status</th></tr></thead>
        <tbody>{detail.rows.map(row=><tr key={row.mode}><th scope="row">{row.mode}</th><td>{row.ndcg10?.toFixed(3)??"None"}</td>
          <td>{row.p95_ms===null?"None":row.p95_ms.toFixed(1)+" ms"}</td><td>{row.status}</td></tr>)}</tbody></table></div></>}
  </section>;
}
