import {useState} from "react";
import {useStage} from "../components/Cabinet";

export const CREATOR="Muhammad Musab Abdullah";
export const REPOSITORY="https://github.com/M-Musab-A-23/Findit";
export const PROFILES=[
  {id:"linkedin",name:"LinkedIn",detail:"muhammadmusababdullah",url:"https://www.linkedin.com/in/muhammadmusababdullah/"},
  {id:"github",name:"GitHub",detail:"M-Musab-A-23",url:"https://github.com/M-Musab-A-23"},
];
const outside={target:"_blank",rel:"noopener noreferrer"} as const;

export function About() {
  const [hover,setHover]=useState("");
  useStage({view:"home",drawers:[{id:"creator",label:"Musab"}],open:"creator",hover,onHover:setHover,
    cards:PROFILES.map(item=>({id:item.id,name:item.detail,kind:item.name,hint:"Click to visit"})).reverse(),
    onPick:id=>{const item=PROFILES.find(profile=>profile.id===id);if(item)window.open(item.url,"_blank","noopener,noreferrer")}});
  return <section className="page half home stack">
    <h1>Hi, I'm Musab</h1>
    <p className="lead">I'm {CREATOR}, a fourth-year Software Engineering student at NUST SEECS in Pakistan, and I made Findit.</p>
    <p>I built Findit because I often remember what a file was about, but not what I called it.</p>
    <h2>Your files stay with you</h2>
    <p>Everything Findit reads or copies is kept on your own computer. Nothing is sent to me or anyone else. There is no account, no tracking and no server of mine. You can turn off reading or hide a drawer in Settings, and Findit deletes what it kept about it.</p>
    <h2>Find me online</h2>
    <div className="panel"><ul className="rows">{PROFILES.map(item=><li key={item.id} className={`row${hover===item.id?" row--on":""}`}
      onMouseEnter={()=>setHover(item.id)} onMouseLeave={()=>setHover("")}>
      <span className="row-name"><a className="button button--quiet" href={item.url} {...outside}>{item.name}<span className="visually-hidden"> (opens in a new tab)</span></a></span>
      <span className="row-side">{item.detail}</span></li>)}</ul></div>
    <h2>The project</h2>
    <p>The code is <a href={REPOSITORY} {...outside}>on GitHub</a>. Findit began as a fork of <a href="https://github.com/Unknown-086/Beluga_Search_Engine" {...outside}>Beluga Search Engine</a>, and the work of its contributors is kept in the project.</p>
  </section>;
}

export function Footer({about}:{about:(event:React.MouseEvent)=>void}) {
  return <footer className="foot">
    <p>Made by <a href="/about" onClick={about}>{CREATOR}</a></p>
    <nav aria-label="Creator links">{PROFILES.map(item=><a key={item.id} href={item.url} {...outside}>{item.name}</a>)}
      <a href={REPOSITORY} {...outside}>Source code</a></nav>
  </footer>;
}
