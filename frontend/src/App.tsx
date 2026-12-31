import {useEffect,useMemo,useRef,useState} from "react";
import {ShieldCheck,MapPin,Users,AlertTriangle,Navigation,Radio,Trash2,CheckCircle2,Activity,Bot,Share2} from "lucide-react";
import MapView from "./MapView";
import {languages,t} from "./i18n";

const API=import.meta.env.VITE_API_BASE||"http://localhost:8000";

type Contact={id:number;name:string;phone_e164:string;relationship:string;consent_status?:string;invite_token?:string};
type TripEvent={id:number;trip_id:string;event_type:string;detail:string;created_at:string};

export default function App(){
 const [lang,setLang]=useState("en");
 const [backendOk,setBackendOk]=useState<boolean|null>(null);
 const [position,setPosition]=useState<[number,number]|null>(null);
 const [destination,setDestination]=useState("Bengaluru MG Road");
 const [destLat,setDestLat]=useState("");
 const [destLng,setDestLng]=useState("");
 const [solo,setSolo]=useState(false);
 const [trip,setTrip]=useState<any>(null);
 const [sharing,setSharing]=useState(false);
 const [riskLevel,setRiskLevel]=useState("low");
 const [telemetry,setTelemetry]=useState<any>(null);
 const [wsConnected,setWsConnected]=useState(false);
 const [copilot,setCopilot]=useState<any>(null);
 const [copilotQ,setCopilotQ]=useState("");
 const [shareInfo,setShareInfo]=useState<any>(null);
 const [alert,setAlert]=useState<any>(null);
 const [events,setEvents]=useState<TripEvent[]>([]);
 const [contacts,setContacts]=useState<Contact[]>([]);
 const [contactName,setContactName]=useState("");
 const [phone,setPhone]=useState("");
 const [relationship,setRelationship]=useState("Trusted contact");
 const [police,setPolice]=useState<any[]>([]);
 const [emergencyInfo,setEmergencyInfo]=useState<any>(null);
 const [sosConfirm,setSosConfirm]=useState(false);
 const [sosCountdown,setSosCountdown]=useState<number|null>(null);
 const [deterrentActive,setDeterrentActive]=useState(false);
 const [deterrentScript,setDeterrentScript]=useState("");
 const [message,setMessage]=useState("");
 const [loading,setLoading]=useState(false);
 const watch=useRef<number|null>(null);
 const socket=useRef<WebSocket|null>(null);
 const tr=(key:string)=>t(lang,key);

 useEffect(()=>{
  fetch(API+"/health").then(r=>setBackendOk(r.ok)).catch(()=>setBackendOk(false));
  fetch(API+"/api/contacts").then(r=>r.json()).then(setContacts).catch(()=>{});
 },[]);

 async function refreshEvents(tripId:string){
  try{
   const r=await fetch(`${API}/api/trips/${tripId}/events`);
   if(r.ok)setEvents(await r.json());
  }catch{}
 }

 useEffect(()=>{
  if(!trip)return;
  refreshEvents(trip.trip_id);
  const ws=new WebSocket(API.replace("http","ws")+`/ws/trips/${trip.trip_id}`);
  socket.current=ws;
  ws.onopen=()=>setWsConnected(true);
  ws.onclose=()=>setWsConnected(false);
  ws.onmessage=e=>{
   const d=JSON.parse(e.data);
   if(d.risk_level)setRiskLevel(d.risk_level);
   if(d.risk_score!==undefined)setTelemetry(d);
   if(d.copilot_guidance)setCopilot(d.copilot_guidance);
   if(d.lat&&d.lng)setPosition([d.lat,d.lng]);
   if(d.type==="safety_alert"){
    setAlert(d);
    refreshEvents(trip.trip_id);
   }else if(d.type==="trip_completed"){
    setSharing(false);
   }
  };
  return()=>{setWsConnected(false);ws.close();};
 },[trip]);

 const route=useMemo(()=>trip?.route_geometry?.map((p:any)=>[p.lat,p.lng] as [number,number])||[],[trip]);

 function locate(){
  if(!navigator.geolocation){
   setMessage("Geolocation is unavailable in this browser. You can use the sample coordinates.");
   return;
  }
  navigator.geolocation.getCurrentPosition(
   p=>{setPosition([p.coords.latitude,p.coords.longitude]);setMessage("Location permission granted.");},
   ()=>setMessage("Location permission denied. Enable it in browser settings or use sample coordinates."),
   {enableHighAccuracy:true,timeout:15000}
  );
 }

 function useSampleBengaluru(){
  setPosition([12.9716,77.5946]);
  setDestination("Indiranagar Metro");
  setDestLat("12.9784");
  setDestLng("77.6408");
  setMessage("Sample Bengaluru origin and destination loaded.");
 }

 async function startTrip(){
  if(!position){locate();return;}
  if(!destLat||!destLng){setMessage("For route monitoring, enter destination latitude and longitude.");return;}
  setLoading(true);
  try{
   const r=await fetch(API+"/api/trips",{
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({
     origin:{lat:position[0],lng:position[1]},
     destination:{lat:Number(destLat),lng:Number(destLng)},
     destination_label:destination,
     solo_mode:solo,
     locale:lang
    })
   });
   const d=await r.json();
   if(!r.ok)throw Error(d.detail||"Could not create trip");
   setTrip(d);
   setRiskLevel("low");
   setMessage("Trip started. Enable live GPS sharing.");
  }catch(e:any){
   setMessage(e.message);
  }finally{
   setLoading(false);
  }
 }

 async function completeTrip(){
  if(!trip)return;
  stopSharing();
  try{
   const r=await fetch(`${API}/api/trips/${trip.trip_id}/complete`,{method:"POST"});
   if(!r.ok)throw Error("Could not complete trip");
   await refreshEvents(trip.trip_id);
   setTrip(null);
   setAlert(null);
   setShareInfo(null);
   setRiskLevel("low");
   setMessage("Trip completed and location sharing stopped.");
  }catch(e:any){
   setMessage(e.message);
  }
 }

 function startSharing(){
  if(!trip||!navigator.geolocation)return;
  watch.current=navigator.geolocation.watchPosition(async p=>{
   const lat=p.coords.latitude,lng=p.coords.longitude;
   setPosition([lat,lng]);
   try{
    const r=await fetch(API+"/api/telemetry",{
     method:"POST",
     headers:{"Content-Type":"application/json"},
     body:JSON.stringify({
      trip_id:trip.trip_id,lat,lng,
      speed_mps:p.coords.speed,
      accuracy_m:p.coords.accuracy,
      heading:p.coords.heading,
      recorded_at:new Date().toISOString()
     })
    });
    const d=await r.json();
    if(d.risk_level)setRiskLevel(d.risk_level);
    if(d.risk_score!==undefined)setTelemetry(d);
    if(d.type==="safety_alert")setAlert(d);
   }catch{}
  },err=>setMessage(err.message),{enableHighAccuracy:true,maximumAge:5000,timeout:15000});
  setSharing(true);
  setMessage("Location sharing is active while this page remains visible.");
 }

 function stopSharing(){
  if(watch.current!==null)navigator.geolocation.clearWatch(watch.current);
  watch.current=null;
  setSharing(false);
 }

 async function runSimulation(scenario:"normal"|"traffic_diversion"|"off_route_scam"|"long_stop"){
  if(!trip)return;
  setLoading(true);
  try{
   const r=await fetch(`${API}/api/trips/${trip.trip_id}/simulate`,{
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({scenario})
   });
   const d=await r.json();
   if(!r.ok)throw Error(d.detail||"Simulation failed");
   const fin=d.final;
   if(fin){
    setTelemetry(fin);
    setRiskLevel(fin.risk_level);
    if(fin.copilot_guidance)setCopilot(fin.copilot_guidance);
    else setCopilot(null);
    if(fin.lat&&fin.lng)setPosition([fin.lat,fin.lng]);
    if(fin.type==="safety_alert")setAlert(fin);
    else setAlert(null);
   }
   setMessage(`Simulated "${scenario.replace("_"," ")}" (${d.steps?.length||0} GPS points).`);
   refreshEvents(trip.trip_id);
  }catch(e:any){
   setMessage(e.message);
  }finally{
   setLoading(false);
  }
 }

 async function askCopilot(customQ?:string){
  const question=customQ??copilotQ;
  try{
   const r=await fetch(`${API}/api/copilot/guidance`,{
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({
     trip_id:trip?.trip_id||null,
     question,
     risk_score:telemetry?.risk_score??0,
     risk_level:riskLevel,
     deviation_m:telemetry?.deviation_m??0,
     reasons:telemetry?.reasons??[],
     solo_mode:solo
    })
   });
   if(r.ok){
    setCopilot(await r.json());
    if(!customQ)setCopilotQ("");
   }
  }catch{
   setMessage("Co-pilot guidance temporarily unavailable.");
  }
 }

 async function respondInvite(token:string,action:"accept"|"revoke"){
  try{
   const r=await fetch(`${API}/api/contacts/invite/${token}/respond`,{
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({action})
   });
   if(!r.ok)throw Error("Could not update consent");
   const updated=await r.json();
   setContacts(contacts.map(c=>c.invite_token===token?{...c,consent_status:updated.consent_status}:c));
   setMessage(`Contact consent updated to "${updated.consent_status}".`);
  }catch(e:any){
   setMessage(e.message);
  }
 }

 async function enableShare(){
  if(!trip)return;
  try{
   const r=await fetch(`${API}/api/trips/${trip.trip_id}/share`,{
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({passenger_consent:true,expires_minutes:120})
   });
   const d=await r.json();
   if(!r.ok)throw Error(d.detail||"Could not create share link");
   setShareInfo(d);
   setMessage("Consent-based live trip link created.");
   refreshEvents(trip.trip_id);
  }catch(e:any){
   setMessage(e.message);
  }
 }

 async function revokeShare(){
  if(!trip)return;
  try{
   const r=await fetch(`${API}/api/trips/${trip.trip_id}/share/revoke`,{method:"POST"});
   if(!r.ok)throw Error("Could not revoke share link");
   setShareInfo(null);
   setMessage("Live trip sharing revoked immediately.");
   refreshEvents(trip.trip_id);
  }catch(e:any){
   setMessage(e.message);
  }
 }

 async function addContact(){
  try{
   const r=await fetch(API+"/api/contacts",{
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({name:contactName,phone_e164:phone,relationship})
   });
   const d=await r.json();
   if(!r.ok)throw Error(d.detail);
   setContacts([...contacts,d]);
   setContactName("");
   setPhone("");
   setMessage("Contact saved. Notification delivery requires provider setup.");
  }catch(e:any){
   setMessage(e.message);
  }
 }

 async function removeContact(id:number){
  try{
   const r=await fetch(`${API}/api/contacts/${id}`,{method:"DELETE"});
   if(!r.ok)throw Error("Could not remove contact");
   setContacts(contacts.filter(c=>c.id!==id));
   setMessage("Contact removed.");
  }catch(e:any){
   setMessage(e.message);
  }
 }

 async function findPolice(){
  if(!position)return;
  try{
   const r=await fetch(`${API}/api/places/police?lat=${position[0]}&lng=${position[1]}&country=IN`);
   const d=await r.json();
   setPolice(d.results||[]);
   if(d.emergency_numbers)setEmergencyInfo(d.emergency_numbers);
  }catch{
   setMessage("Police directory temporarily unavailable.");
  }
 }

 useEffect(()=>{
  if(sosCountdown===null)return;
  if(sosCountdown<=0){
   setSosCountdown(null);
   setSosConfirm(true);
   return;
  }
  const id=setTimeout(()=>setSosCountdown(sosCountdown-1),1000);
  return()=>clearTimeout(id);
 },[sosCountdown]);

 async function startDeterrentCall(){
  if(!trip)return;
  try{
   const r=await fetch(`${API}/api/trips/${trip.trip_id}/sos/deterrent`,{
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({trip_id:trip.trip_id})
   });
   const d=await r.json();
   if(!r.ok)throw Error(d.detail||"Could not start deterrent mode");
   setDeterrentScript(d.script);
   setDeterrentActive(true);
   refreshEvents(trip.trip_id);
  }catch(e:any){
   setMessage(e.message);
  }
 }

 async function sendSOS(){
  if(!trip)return;
  try{
   const r=await fetch(`${API}/api/trips/${trip.trip_id}/sos`,{
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({trip_id:trip.trip_id,reason:"Passenger requested SOS",user_confirmed:true})
   });
   const d=await r.json();
   setMessage(d.message+" "+d.police_dispatch);
   setSosConfirm(false);
   refreshEvents(trip.trip_id);
  }catch{
   setMessage("SOS request failed. Contact local emergency services directly.");
  }
 }

 return <main className="shell">
  <header>
   <div className="brand">
    <div className="logo"><ShieldCheck/></div>
    <div><h1>{tr("title")}</h1><p>{tr("subtitle")}</p></div>
   </div>
   <div className="header-right">
    <span className={`pill ${backendOk?"ok":"off"}`}>{backendOk===null?"Checking API…":backendOk?"API Connected":"API Offline"}</span>
    <select aria-label={tr("language")} value={lang} onChange={e=>setLang(e.target.value)}>
     {languages.map(l=><option value={l.id} key={l.id}>{l.label}</option>)}
    </select>
   </div>
  </header>

  <section className="hero">
   <div>
    <span className="eyebrow">{tr("heroEyebrow")}</span>
    <h2>{tr("heroTitle")}<br/><em>{tr("heroEm")}</em></h2>
    <p>{tr("heroDesc")}</p>
   </div>
   <div className="hero-icon"><Navigation size={48}/></div>
  </section>

  <div className="layout">
   <section className="main-col">
    <div className="map-wrap">
     <MapView position={position} route={route} police={police} riskLevel={riskLevel}/>
     <div className="map-tag"><Radio size={14}/> {sharing?"LIVE LOCATION":"MAP PREVIEW"}</div>
    </div>

    <div className="card">
     <div className="section-title"><Navigation/><h3>{tr("route")}</h3></div>
     <label>{tr("destination")}<input value={destination} onChange={e=>setDestination(e.target.value)} placeholder="e.g. Bengaluru airport"/></label>
     <div className="two">
      <label>Destination latitude<input value={destLat} onChange={e=>setDestLat(e.target.value)} placeholder="12.9716"/></label>
      <label>Destination longitude<input value={destLng} onChange={e=>setDestLng(e.target.value)} placeholder="77.5946"/></label>
     </div>
     <label className="check"><input type="checkbox" checked={solo} onChange={e=>setSolo(e.target.checked)}/>{tr("solo")}</label>
     <div className="actions">
      <button className="primary" onClick={locate}><MapPin size={16}/> {tr("getLocation")}</button>
      <button className="secondary" onClick={useSampleBengaluru}>{tr("sampleRoute")}</button>
      <button className="primary" disabled={loading||!!trip} onClick={startTrip}>{tr("start")}</button>
      {trip&&<button className={sharing?"danger":"primary"} onClick={sharing?stopSharing:startSharing}>{sharing?tr("stop"):tr("startSharing")}</button>}
      {trip&&<button className="secondary" onClick={completeTrip}><CheckCircle2 size={16}/> {tr("endTrip")}</button>}
     </div>
     {trip&&<p className="small">Trip {trip.trip_id.slice(0,8)} · Planned {(trip.route_distance_m/1000).toFixed(1)} km · Approx. {(trip.route_duration_s/60).toFixed(0)} min</p>}
     {trip&&<div className="sim-box">
      <span className="small"><strong>Route Simulator (Deterministic Check):</strong></span>
      <div className="actions">
       <button className="secondary" disabled={loading} onClick={()=>runSimulation("normal")}>Normal Route</button>
       <button className="secondary" disabled={loading} onClick={()=>runSimulation("traffic_diversion")}>Traffic Diversion</button>
       <button className="danger" disabled={loading} onClick={()=>runSimulation("off_route_scam")}>Off-Route Scam</button>
       <button className="secondary" disabled={loading} onClick={()=>runSimulation("long_stop")}>Long Stop</button>
      </div>
     </div>}
     {trip&&<div className="sim-box">
      <div className="actions">
       {!shareInfo
        ?<button className="secondary" onClick={enableShare}><Share2 size={14}/> {tr("share")}</button>
        :<button className="danger" onClick={revokeShare}>Revoke live share</button>}
      </div>
      {shareInfo&&<p className="small">Share token: <code>{shareInfo.share_token}</code> (expires {new Date(shareInfo.expires_at).toLocaleTimeString()})</p>}
     </div>}
     <p className="notice">{tr("warning")}</p>
    </div>

    <div className="card">
     <div className="section-title"><Users/><h3>{tr("contacts")}</h3></div>
     <div className="two">
      <label>{tr("name")}<input value={contactName} onChange={e=>setContactName(e.target.value)}/></label>
      <label>{tr("phone")}<input value={phone} onChange={e=>setPhone(e.target.value)} placeholder="+919876543210"/></label>
     </div>
     <label>Relationship<input value={relationship} onChange={e=>setRelationship(e.target.value)}/></label>
     <button className="secondary" onClick={addContact} disabled={!contactName||!phone}>{tr("add")}</button>
     {contacts.map(c=><div className="contact" key={c.id}>
      <span>{c.name} <span className={`badge ${c.consent_status||"pending"}`}>{c.consent_status||"pending"}</span><small>{c.relationship} · {c.phone_e164}</small></span>
      <div className="contact-actions">
       {c.invite_token&&c.consent_status!=="accepted"&&<button className="secondary" onClick={()=>respondInvite(c.invite_token!,"accept")}>Accept</button>}
       {c.invite_token&&c.consent_status==="accepted"&&<button className="secondary" onClick={()=>respondInvite(c.invite_token!,"revoke")}>Revoke</button>}
       <button className="icon-btn" aria-label={`Remove ${c.name}`} onClick={()=>removeContact(c.id)}><Trash2 size={14}/></button>
      </div>
     </div>)}
    </div>
   </section>

   <aside className="side-col">
    <div className="card status">
     <div className="section-title"><ShieldCheck/><h3>{tr("status")}</h3></div>
     <div className="status-line"><span className={`dot ${riskLevel}`}/>{trip?`${tr("tripActive")} · Risk: ${riskLevel.toUpperCase()}`:tr("notTravelling")}</div>
     {trip&&<p className="small">Live WebSocket: {wsConnected?"Connected":"Reconnecting…"}</p>}
     {telemetry&&<p className="small">Score: {telemetry.risk_score}/100 · Deviation: {telemetry.deviation_m}m · Persistence: {telemetry.consecutive_deviations}</p>}
     <p className="small">GPS permission is requested only when you start location sharing.</p>
     <button className="secondary full" onClick={findPolice} disabled={!position}>{tr("police")}</button>
     {emergencyInfo&&<div className="copilot-box"><strong>Emergency ({emergencyInfo.country})</strong><p>Unified: {emergencyInfo.unified_emergency} · Police: {emergencyInfo.police}</p><small>{emergencyInfo.disclaimer}</small></div>}
     {police.map((p,i)=><div className="contact" key={i}><span>{p.name}{p.distance_m!=null?` (${(p.distance_m/1000).toFixed(2)} km)`:""}<small>{p.phone?`${p.phone} · `:""}{p.verification}</small></span>{p.navigation_url&&<a className="nav-link" href={p.navigation_url} target="_blank" rel="noreferrer">Directions</a>}</div>)}
    </div>

    <div className="sos-card">
     <AlertTriangle size={26}/><h3>Emergency assistance</h3>
     <p>{tr("sosDesc")}</p>
     <div className="actions">
      <button className="secondary" disabled={!trip||sosCountdown!==null} onClick={()=>setSosCountdown(10)}>{tr("silentCheckin")}</button>
      <button className="secondary" disabled={!trip} onClick={startDeterrentCall}>{tr("deterrentMode")}</button>
     </div>
     {sosCountdown!==null&&<div className="copilot-box">
      <strong>Silent check-in: {sosCountdown}s</strong>
      <p>Tap I&apos;m Safe to cancel, or wait for SOS confirmation.</p>
      <button className="secondary" onClick={()=>setSosCountdown(null)}>{tr("safe")}</button>
     </div>}
     {deterrentActive&&<div className="copilot-box">
      <strong>Deterrent Call Active</strong>
      <p>&ldquo;{deterrentScript}&rdquo;</p>
      <button className="secondary" onClick={()=>setDeterrentActive(false)}>End Deterrent View</button>
     </div>}
     {!sosConfirm
      ?<button className="sos" disabled={!trip} onClick={()=>setSosConfirm(true)}>{tr("sos")}</button>
      :<><p className="confirm">{tr("confirm")}</p><button className="sos" onClick={sendSOS}>Confirm SOS</button><button className="cancel" onClick={()=>setSosConfirm(false)}>Cancel</button></>}
    </div>

    {alert&&<div className="alert"><strong>{tr("alertTitle")}</strong><p>{alert.message}</p><p>{alert.reasons?.join(" · ")}</p><button className="secondary" onClick={()=>setAlert(null)}>{tr("safe")}</button></div>}
    <div className="card">
     <div className="section-title"><Bot/><h3>{tr("copilotTitle")}</h3></div>
     <p className="small">{tr("copilotSub")}</p>
     {copilot&&<div className="copilot-box"><strong>{copilot.headline}</strong><p>{copilot.summary}</p><ul>{copilot.suggested_steps?.map((s:string,i:number)=><li key={i}>{s}</li>)}</ul></div>}
     <div className="two">
      <input value={copilotQ} onChange={e=>setCopilotQ(e.target.value)} placeholder="Ask: Why did I get an alert?"/>
      <button className="secondary" onClick={()=>askCopilot()}>Ask Co-Pilot</button>
     </div>
    </div>
    {events.length>0&&<div className="card"><div className="section-title"><Activity/><h3>Trip audit log</h3></div>{events.slice(0,5).map(ev=><div className="contact" key={ev.id}><span>{ev.event_type}<small>{new Date(ev.created_at).toLocaleTimeString()}</small></span></div>)}</div>}
    {message&&<div className="message" role="status">{message}</div>}
   </aside>
  </div>

  <footer>Wayora AI · Prototype · Not a substitute for official emergency services. <a href="https://www.openstreetmap.org/copyright">Map data © OpenStreetMap</a></footer>
 </main>
}
