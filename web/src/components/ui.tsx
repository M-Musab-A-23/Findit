import {useEffect, useRef, useState} from "react";
import type {ButtonHTMLAttributes, ReactNode} from "react";
import {openFile} from "../api/client";
import type {LocalFile, Location} from "../api/client";

export function Button({children,kind="plain",className="",...props}:
  ButtonHTMLAttributes<HTMLButtonElement> & {kind?: "plain"|"primary"|"quiet"|"danger"}) {
  return <button type="button" {...props} className={`button button--${kind} ${className}`}>{children}</button>;
}

export function Notice({children,action,error=false}: {children:ReactNode;action?:ReactNode;error?:boolean}) {
  return <div className={`notice${error ? " notice--error" : ""}`} role={error ? "alert" : "status"}>
    <div>{children}</div>{action}
  </div>;
}

export function Confirm({title,children,danger,action,confirm,cancel,busy}: {
  title:string;children:ReactNode;danger?:boolean;action:string;confirm:()=>void;cancel:()=>void;busy:boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    const before = document.activeElement as HTMLElement | null;
    dialog?.showModal();
    return () => {dialog?.close();if(before?.isConnected)before.focus();};
  }, []);
  return <dialog ref={ref} aria-labelledby="confirm-title" onCancel={event=>{event.preventDefault();cancel()}}>
    <h2 id="confirm-title">{title}</h2><p>{children}</p>
    <div className="actions"><Button onClick={cancel} autoFocus disabled={busy}>Cancel</Button>
      <Button kind={danger?"danger":"primary"} onClick={confirm} disabled={busy}>{action}</Button></div>
  </dialog>;
}

export function locationText(location: Location) {
  if (location.page) return `page ${location.page}`;
  if (location.slide) return `slide ${location.slide}`;
  if (location.sheet) return `sheet ${location.sheet}, row ${location.row_start}`;
  if (location.row_start) return location.row_end && location.row_end!==location.row_start
    ? `rows ${location.row_start} to ${location.row_end}` : `row ${location.row_start}`;
  if (location.line_start) return location.line_end && location.line_end!==location.line_start
    ? `lines ${location.line_start} to ${location.line_end}` : `line ${location.line_start}`;
  if (location.paragraph) return `paragraph ${location.paragraph}`;
  return location.heading_path?.join(" / ") || "excerpt";
}

export function Marked({text,highlights=[]}: {text:string;highlights?:[number,number][]}) {
  const characters = Array.from(text);
  let start = 0;
  const spans: ReactNode[] = [];
  for (const [left,right] of [...highlights].sort((a,b)=>a[0]-b[0])) {
    if(left<start || left>=right || right>characters.length) continue;
    spans.push(characters.slice(start,left).join(""),<mark key={left}>{characters.slice(left,right).join("")}</mark>);
    start = right;
  }
  return <>{spans}{characters.slice(start).join("")}</>;
}

/** Puts a search in quotation marks, unless it already has its own. */
export const quoted=(query:string)=>/^"[^"]*"$/.test(query)?`“${query.slice(1,-1)}”`:`“${query}”`;
export const plural=(count:number,word:string)=>`${count.toLocaleString()} ${word}${count===1?"":"s"}`;
export const day=(value:string)=>new Date(value).toLocaleDateString(undefined,{day:"numeric",month:"short",year:"numeric"});
export function size(bytes:number) {
  if(bytes<1024)return `${bytes} B`;
  const units=["KB","MB","GB","TB"];
  let value=bytes/1024, unit=0;
  while(value>=1024&&unit<units.length-1){value/=1024;unit++}
  return `${value<10?value.toFixed(1):Math.round(value)} ${units[unit]}`;
}
export const message=(error:unknown,fallback:string)=>error instanceof Error&&error.name!=="TypeError"?error.message:fallback;

/** Says on a lifted card what a click will do. */
export const cardHint=(file:LocalFile)=>file.can_open?"Click to open":"Click to show in folder";
/** Opens one file from the cabinet. Programs are never started, so they are shown in their folder. */
export const openCard=(file:LocalFile)=>openFile(file.id,file.can_open?"open":"reveal").then(()=>
  file.can_open?`Opening ${file.name}`:`Findit doesn't start programs, so ${file.name} is shown in its folder.`);
export const NO_REPLY="Findit is not responding. Check that it is still running.";

/** Opens a file with its usual program, or shows it in File Explorer. */
export function FileActions({file,compact=false}:{file:LocalFile;compact?:boolean}) {
  const [note,setNote]=useState("");
  const run=(how:"open"|"reveal")=>{
    setNote("");
    openFile(file.id,how).catch(error=>setNote(message(error,"Findit is not responding. Check that it is still running.")));
  };
  return <>{file.can_open&&<Button kind={compact?"quiet":"plain"} aria-label={`Open ${file.name}`} onClick={()=>run("open")}>Open</Button>}
    <Button kind="quiet" aria-label={`Show in folder: ${file.name}`} onClick={()=>run("reveal")}>Show in folder</Button>
    {note&&<span className="row-why" role="alert">{note}</span>}</>;
}
