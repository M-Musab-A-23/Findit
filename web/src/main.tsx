import {StrictMode,useCallback,useEffect,useRef,useState} from "react";
import type {FormEvent} from "react";
import {createRoot} from "react-dom/client";
import {collectionList,getPlaces,session} from "./api/client";
import type {Collection,Places} from "./api/client";
import {Cabinet,StageContext,calm,emptyStage,useStage} from "./components/Cabinet";
import type {Stage} from "./components/Cabinet";
import {Microphone} from "./components/Microphone";
import {Button,Notice,message} from "./components/ui";
import {About,Footer} from "./pages/About";
import {Documents,ImportFiles,JobPage,JobsPage} from "./pages/Documents";
import {Drawers} from "./pages/Drawers";
import {FileResults,noFilters} from "./pages/Files";
import type {NameFilters} from "./pages/Files";
import {Help} from "./pages/Help";
import {Home} from "./pages/Home";
import {TextResults,noTextFilters} from "./pages/Search";
import type {TextFilters} from "./pages/Search";
import {Evaluation,Settings} from "./pages/Settings";
import logo from "./icon-small.png";
import "./styles/tokens.css";

/** Search details live in the tab's history entry, so Back and reload work without putting them in the address. */
type Look="all"|"names"|"added";
interface Entry {query:string; look:Look; names:NameFilters; text:TextFilters; place:string; folder:string; inside:boolean; start:number}
interface Spot {path:string; entry:Entry}
const blank:Entry={query:"",look:"all",names:noFilters,text:noTextFilters,place:"",folder:"",inside:false,start:0};
const here=():Spot=>({path:location.pathname,entry:{...blank,...history.state?.findit}});
const links=[["Search","/"],["Drawers","/drawers"],["Documents","/collections"],["Settings","/settings"],["Help","/help"],["About","/about"]] as const;
const THEME="findit-look";
const saved=()=>{try{return localStorage.getItem(THEME)}catch{return null}};
let opening:Promise<void>|null=null;

function Results({entry,change,places,collections,navigate,openFolder}:{
  entry:Entry;change:(value:Partial<Entry>)=>void;places:Places;collections:Collection[];navigate:(url:string)=>void;openFolder:(place:string,folder:string)=>void;
}) {
  const [text,setText]=useState(entry.query);
  useEffect(()=>setText(entry.query),[entry.query]);
  return <section className="page wide stack">
    <h1 className="visually-hidden">Search results</h1>
    <form role="search" className="query" onSubmit={(event:FormEvent)=>{event.preventDefault();if(text.trim())change({query:text.trim()})}}>
      <input type="search" aria-label="Search" autoComplete="off" maxLength={400} value={text} onChange={event=>setText(event.target.value)}/>
      <Microphone heard={setText} done={value=>change({query:value})}/>
      <Button type="submit" kind="primary" disabled={!text.trim()}>Search</Button></form>
    <div className="switch" role="radiogroup" aria-label="Where to search">
      {([["all","Everything"],["names","File names only"],...(collections.length||entry.look==="added"?[["added","Added documents"]]:[])] as [Look,string][])
        .map(([look,label])=><label key={look}><input className="visually-hidden" type="radio" name="where" checked={entry.look===look} onChange={()=>change({look})}/>{label}</label>)}</div>
    {entry.look==="added"?<TextResults query={entry.query} collections={collections} filters={entry.text} setFilters={value=>change({text:value})} navigate={navigate}/>:
      <FileResults query={entry.query} everything={entry.look==="all"} places={places} filters={entry.names} setFilters={value=>change({names:value})} openFolder={openFolder} search={value=>change({query:value})}/>}
  </section>;
}

function Plain({title,children}:{title:string;children:React.ReactNode}) {
  useStage({view:"home",drawers:[],open:"",cards:[]});
  return <section className="page half stack"><h1>{title}</h1>{children}</section>;
}

function App() {
  const [spot,setSpot]=useState(here);
  const [query,setQuery]=useState(()=>here().entry.query);
  const [leaving,setLeaving]=useState(false);
  const [stage,setStage]=useState<Stage>(emptyStage);
  const [collections,setCollections]=useState<Collection[]>([]);
  const [places,setPlaces]=useState<Places|null>(null);
  const [connected,setConnected]=useState(false);
  const [error,setError]=useState("");
  const [dark,setDark]=useState(()=>saved()!=="light");
  const main=useRef<HTMLElement|null>(null);
  const turn=useRef(0);
  const {path,entry}=spot;

  const go=useCallback((url:string,next:Partial<Entry>={})=>{
    const moving=new URL(url,location.origin).pathname!==location.pathname;
    history.pushState({findit:{...blank,...next}},"",url);
    window.clearTimeout(turn.current);
    const arrive=()=>{
      setSpot(here());setLeaving(false);
      if(moving){scrollTo(0,0);requestAnimationFrame(()=>(document.getElementById("findit-query")||main.current)?.focus({preventScroll:true}))}
    };
    if(!moving||calm())arrive();else{setLeaving(true);turn.current=window.setTimeout(arrive,180)}
  },[]);
  const navigate=useCallback((url:string)=>go(url),[go]);
  /** Changes the current page without adding a step to Back. */
  const change=(value:Partial<Entry>)=>{
    const next={...entry,...value};
    if(value.query!==undefined)setQuery(value.query);
    history.replaceState({findit:next},"");setSpot({path,entry:next});
  };
  const reload=useCallback(()=>collectionList().then(data=>setCollections(data.items)).catch(e=>setError(message(e,"Your documents could not be loaded."))),[]);
  const refresh=useCallback(()=>getPlaces().then(setPlaces).catch(e=>setError(message(e,"Your drawers could not be loaded."))),[]);

  function connect() {
    const ticket=new URLSearchParams(location.hash.slice(1)).get("ticket")||undefined;
    if(location.hash)history.replaceState(history.state,"",location.pathname+location.search);
    if(!opening)opening=session(ticket).catch(reason=>{opening=null;throw reason});
    void opening.then(()=>{setError("");return Promise.all([reload(),refresh()])}).then(()=>setConnected(true))
      .catch(()=>setError("This window has expired. Open Findit again from its icon."));
  }
  useEffect(()=>{
    const sync=()=>{window.clearTimeout(turn.current);setLeaving(false);const next=here();setSpot(next);if(next.path!=="/")setQuery(next.entry.query)};
    // A new launch link pasted into an open tab only changes the hash, so it needs its own exchange.
    const relink=()=>{if(new URLSearchParams(location.hash.slice(1)).has("ticket")){opening=null;connect()}};
    window.addEventListener("popstate",sync);window.addEventListener("hashchange",relink);connect();
    return()=>{window.removeEventListener("popstate",sync);window.removeEventListener("hashchange",relink)};
  },[]);
  useEffect(()=>{
    // An open window stays signed in while it is not being used.
    if(!connected)return;
    const timer=window.setInterval(()=>void session().catch(()=>{}),10*60_000);
    return()=>window.clearInterval(timer);
  },[connected]);
  useEffect(()=>{
    if(places?.state!=="reading")return;
    const timer=window.setInterval(()=>void getPlaces().then(setPlaces).catch(()=>{}),1000);
    return()=>window.clearInterval(timer);
  },[places?.state]);
  useEffect(()=>{
    document.documentElement.dataset.theme=dark?"dark":"light";
    try{localStorage.setItem(THEME,dark?"dark":"light")}catch{/* The choice then lasts for this tab only. */}
  },[dark]);

  const importing=path.match(/^\/collections\/([^/]+)\/import$/), job=path.match(/^\/jobs\/([^/]+)$/);
  const current=(url:string)=>url==="/"?path==="/"||path==="/search":url==="/collections"?/^\/(collections|jobs)/.test(path):
    url==="/settings"?/^\/(settings|evaluation)/.test(path):path===url;
  const name=path==="/search"?"Results":importing?"Add files":job||path==="/jobs"?"History":links.find(([,url])=>url!=="/"&&current(url))?.[0];
  useEffect(()=>{document.title=name?`${name} - Findit`:"Findit"},[name]);

  function page() {
    if(!connected||!places)return <Plain title={error?"Findit needs to be opened again":"Opening Findit"}>
      {error&&<Notice error action={<Button onClick={connect}>Try again</Button>}>{error}</Notice>}</Plain>;
    if(importing)return <ImportFiles key={importing[1]} collection={collections.find(item=>item.cid===importing[1])} collections={collections}
      navigate={navigate} retryOf={new URLSearchParams(location.search).get("retry")||undefined}/>;
    if(job)return <JobPage key={job[1]} id={job[1]} collections={collections} navigate={navigate} reload={reload}/>;
    switch(path){
      case "/":return <Home places={places} refresh={()=>void refresh()} query={query} setQuery={setQuery}
        submit={value=>go("/search",{query:(value??query).trim()})} toDrawers={place=>go("/drawers",{place,inside:true})}/>;
      case "/help":return <Help navigate={navigate}/>;
      case "/search":return <Results entry={entry} change={change} places={places} collections={collections} navigate={navigate}
        openFolder={(place,folder)=>go("/drawers",{place,folder,inside:true})}/>;
      case "/drawers":return <Drawers places={places} place={entry.place} folder={entry.folder} inside={entry.inside} toSettings={()=>go("/settings")} toHelp={()=>go("/help")}
        start={entry.start} setStart={start=>change({start})}
        peek={place=>change({place,folder:"",start:0})} go={(place,folder,inside)=>go("/drawers",{place,folder,inside})}/>;
      case "/collections":return <Documents collections={collections} cid={entry.place||new URLSearchParams(location.search).get("open")||""}
        choose={cid=>change({place:cid})} navigate={navigate} reload={reload}/>;
      case "/jobs":return <JobsPage collections={collections} navigate={navigate}/>;
      case "/settings":return <Settings places={places} refresh={refresh} navigate={navigate}/>;
      case "/evaluation":return <Evaluation/>;
      case "/about":return <About/>;
      default:return <Plain title="This page doesn't exist"><p className="muted">The address may be old or mistyped.</p>
        <div className="actions"><Button kind="primary" onClick={()=>go("/")}>Go to search</Button></div></Plain>;
    }
  }
  const follow=(url:string)=>(event:React.MouseEvent)=>{
    if(event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
    event.preventDefault();if(url!==path)go(url);
  };
  return <StageContext.Provider value={setStage}><div className={`app${leaving?" leaving":""}`}>
    <a className="skip-link" href="#main" onClick={event=>{event.preventDefault();main.current?.focus()}}>Skip to content</a>
    <header className="top">
      <a className="wordmark" href="/" aria-label="Findit home" onClick={follow("/")}><img src={logo} alt="" width="36" height="36"/>Findit</a>
      <nav aria-label="Main">{links.map(([label,url])=><a key={url} href={url} aria-current={path===url?"page":current(url)?"true":undefined} onClick={follow(url)}>{label}</a>)}</nav>
      <Button onClick={()=>setDark(value=>!value)}>{dark?"Light mode":"Dark mode"}</Button>
    </header>
    <div className="body">
      <Cabinet stage={stage}/>
      <main id="main" ref={main} tabIndex={-1}>
        {connected&&error&&<Notice error action={<Button onClick={()=>{setError("");void reload();void refresh()}}>Try again</Button>}>{error}</Notice>}
        <div key={path}>{page()}</div>
      </main>
    </div>
    <Footer about={follow("/about")}/>
  </div></StageContext.Provider>;
}

createRoot(document.getElementById("root")!).render(<StrictMode><App/></StrictMode>);
