import {createContext,useContext,useEffect,useRef,useState} from "react";

export type View="home"|"away"|"drawers"|"add";
export interface Card {id:string; name:string; kind:string; up?:boolean; bad?:boolean; waiting?:boolean;
  /** What a click does. It is written on the card once the card is lifted. */
  hint?:string}
export interface Drawer {id:string; label:string}
export interface Stage {
  view:View; drawers:Drawer[]; open:string; cards:Card[]; hover?:string; scan?:number;
  /** Pointing at a drawer opens it. Clicking one goes closer. */
  onOpen?:(id:string)=>void; onEnter?:(id:string)=>void; onHover?:(id:string)=>void; onPick?:(id:string)=>void;
}

export const emptyStage:Stage={view:"home",drawers:[],open:"",cards:[]};
export const StageContext=createContext<(stage:Stage)=>void>(()=>{});

/** Lets a page decide what the one shared cabinet shows, so the camera can travel between pages. */
export function useStage(stage:Stage) {
  const show=useContext(StageContext);
  const live=useRef(stage);
  live.current=stage;
  const key=JSON.stringify(stage);
  useEffect(()=>show({...live.current,
    onOpen:id=>live.current.onOpen?.(id),onEnter:id=>(live.current.onEnter||live.current.onOpen)?.(id),onHover:id=>live.current.onHover?.(id),onPick:id=>live.current.onPick?.(id),
  }),[key,show]);
}

export const calm=()=>matchMedia("(prefers-reduced-motion: reduce)").matches;

const NAMES:Record<string,string>={docx:"Word",doc:"Word",xlsx:"Excel",xls:"Excel",pptx:"Slides",ppt:"Slides"};
export const kindOf=(ext:string)=>NAMES[ext]||ext.slice(0,6).toUpperCase()||"File";

const COLUMNS=3, STEP_X=392, STEP_Y=236;

/** A decorative cabinet. Everything it shows is also available as text and controls on the page. */
export function Cabinet({stage}:{stage:Stage}) {
  const [hover,setHover]=useState("");
  const tilt=useRef<HTMLDivElement|null>(null);
  const timer=useRef(0);
  const {view,open,cards}=stage;
  const rows=Math.max(2,Math.min(3,Math.ceil(stage.drawers.length/COLUMNS)));
  const slots=rows*COLUMNS;
  // An open drawer past the last slot takes that slot, so it always has a place in the cabinet.
  const shown=stage.drawers.slice(0,slots);
  const chosen=stage.drawers.find(item=>item.id===open);
  if(chosen&&!shown.includes(chosen))shown[slots-1]=chosen;
  const spot=(index:number)=>[(index%COLUMNS-1)*STEP_X,(Math.floor(index/COLUMNS)-(rows-1)/2)*STEP_Y];
  const at=Math.max(0,shown.findIndex(item=>item.id===open));
  const [sx,sy]=spot(at);
  // Up close, the cabinet starts at the open drawer's row. Rows above it would reach over the page header.
  const first=view==="drawers"?0:Math.floor(at/COLUMNS), last=Math.max(rows-1,first+1);
  const middle=((first+last)/2-(rows-1)/2)*STEP_Y;
  const width=COLUMNS*STEP_X+44, height=(last-first+1)*STEP_Y+60, pull=view==="drawers"?390:520;
  const fit=rows===3?.47:.58;
  // With a drawer of the last column open, the rest of the cabinet would reach over the text beside it.
  const aside=view==="home"&&at%COLUMNS===COLUMNS-1?180:0;
  const cameras:Record<View,string>={
    home:`translate3d(${aside}px,0px,0px) rotateX(-26deg) rotateY(-36deg) scale3d(1,1,1) translate3d(${-sx}px,${-sy}px,-270px)`,
    away:`translate3d(${aside}px,0px,0px) rotateX(-64deg) rotateY(-10deg) scale3d(2.6,2.6,2.6) translate3d(${-sx}px,${-sy}px,-270px)`,
    drawers:`translate3d(${aside}px,0px,0px) rotateX(-22deg) rotateY(-34deg) scale3d(${fit},${fit},${fit}) translate3d(${-10-sx*.12}px,-30px,-60px)`,
    add:`translate3d(${aside}px,0px,0px) rotateX(-22deg) rotateY(34deg) scale3d(.86,.86,.86) translate3d(${-sx}px,${110-sy}px,-270px)`,
  };
  useEffect(()=>{
    if(calm())return;
    const lean=(event:PointerEvent)=>{
      if(event.pointerType!=="mouse"||!tilt.current)return;
      tilt.current.style.transform=
        `rotateY(${(event.clientX/innerWidth-.5)*7}deg) rotateX(${(.5-event.clientY/innerHeight)*5}deg)`;
    };
    window.addEventListener("pointermove",lean,{passive:true});
    return()=>{window.removeEventListener("pointermove",lean);window.clearTimeout(timer.current)};
  },[]);
  const point=(id:string)=>{setHover(id);stage.onHover?.(id)};
  const lifted=stage.hover||hover;
  const gap=54;
  return <div className="stage-track"><div className={`stage${view==="away"?" stage--away":""}`} aria-hidden="true"><div className="stage-fit">
    <div className="s3 tilt" ref={tilt}><div className="s3 cam" style={{transform:cameras[view]}}>
      <div className="face face--wall" style={{left:-width/2,top:middle-height/2,width,height,transform:"translateZ(-6px)"}}/>
      <div className="face" style={{left:-260,top:middle-height/2,width:520,height,transform:`translate3d(${width/2}px,0,-266px) rotateY(90deg)`}}/>
      <div className="face face--top" style={{left:-width/2,top:-260,width,height:520,transform:`translate3d(0,${middle-height/2}px,-266px) rotateX(90deg)`}}/>
      {Array.from({length:(last+1)*COLUMNS},(_,index)=>{
        if(index<first*COLUMNS)return null;
        const drawer=shown[index], isOpen=index===at&&!!drawer;
        const [x,y]=spot(index);
        return <div key={index} className={`s3 drawer${isOpen?" drawer--open":""}`}
          style={{transform:`translate3d(${x}px,${y}px,${isOpen?pull:0}px)`}}>
          {isOpen&&<>
            <div className="face" style={{left:-180,top:-250,width:360,height:500,transform:"translate3d(0,102px,-250px) rotateX(90deg)"}}/>
            <div className="face" style={{left:-250,top:-100,width:500,height:204,transform:"translate3d(-180px,0,-250px) rotateY(90deg)"}}/>
            <div className="face face--side" style={{left:-250,top:-100,width:500,height:204,transform:"translate3d(180px,0,-250px) rotateY(90deg)"}}/>
            {cards.slice(0,8).map((card,i)=>{
              const up=!card.waiting&&(card.up||lifted===card.id);
              const rise=card.waiting?-330-i*12:card.bad?-300:up?-132:0;
              return <div key={card.id} className={`card3d${card.bad?" card3d--bad":up?" card3d--up":""}`}
                onMouseEnter={()=>point(card.id)} onMouseLeave={()=>point("")} onClick={()=>stage.onPick?.(card.id)}
                style={{animationDelay:`${(cards.length-i)*35}ms`,transform:`translate3d(0,${rise}px,${-440+i*gap}px) rotateZ(${card.bad?7:0}deg)`}}>
                <b style={{left:120+(i%3)*58}}>{card.kind}</b><span>{card.name}</span>{up&&card.hint&&<em>{card.hint}</em>}<i/><i/></div>;
            })}
            {!!stage.scan&&<div className="sweep" key={stage.scan}/>}
          </>}
          <button type="button" tabIndex={-1} className={`drawer-front${drawer?"":" drawer-front--blank"}`}
            onClick={()=>{window.clearTimeout(timer.current);if(drawer)stage.onEnter?.(drawer.id)}}
            onMouseEnter={()=>{
              window.clearTimeout(timer.current);
              // A short wait keeps drawers shut while the pointer only passes over them.
              if(drawer&&!isOpen&&view==="drawers")timer.current=window.setTimeout(()=>stage.onOpen?.(drawer.id),140);
            }} onMouseLeave={()=>window.clearTimeout(timer.current)}>
            <span className="drawer-label"><span>{drawer?.label}</span></span><span className="drawer-handle"/>
          </button>
        </div>;
      })}
    </div></div>
  </div></div></div>;
}
