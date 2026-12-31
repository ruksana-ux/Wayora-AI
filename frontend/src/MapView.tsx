import {MapContainer,TileLayer,Marker,Polyline,Popup,useMap} from "react-leaflet";
import L from "leaflet";
import {useEffect} from "react";
import "leaflet/dist/leaflet.css";

const userIcon=L.divIcon({className:"user-pin",html:"●",iconSize:[22,22],iconAnchor:[11,11]});
const destIcon=L.divIcon({className:"dest-pin",html:"◆",iconSize:[22,22],iconAnchor:[11,11]});

function RecenterMap({position,route}:{position:[number,number]|null,route:[number,number][]}){
 const map=useMap();
 useEffect(()=>{
  if(position){
   map.setView(position,Math.max(map.getZoom(),14),{animate:true});
  }else if(route.length>1){
   map.fitBounds(route,{padding:[28,28]});
  }
 },[position,route,map]);
 return null;
}

export default function MapView({position,route,police,riskLevel="low"}:{position:[number,number]|null,route:[number,number][],police:any[],riskLevel?:string}){
 const center=position||route[0]||[12.9716,77.5946];
 const routeColor=riskLevel==="high"?"#ef4444":riskLevel==="medium"?"#f59e0b":"#3b82f6";
 const destination=route.length>1?route[route.length-1]:null;
 return <MapContainer center={center} zoom={14} scrollWheelZoom className="map">
  <TileLayer attribution='&copy; OpenStreetMap contributors' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"/>
  <RecenterMap position={position} route={route}/>
  {position&&<Marker position={position} icon={userIcon}><Popup>Your current location</Popup></Marker>}
  {destination&&<Marker position={destination} icon={destIcon}><Popup>Planned destination</Popup></Marker>}
  {route.length>1&&<Polyline positions={route} color={routeColor} weight={5}/>}
  {police.map((p,i)=>p.lat&&p.lng?<Marker key={i} position={[p.lat,p.lng]}><Popup><strong>{p.name}</strong>{p.phone?`<br/>Tel: ${p.phone}`:""}<br/>{p.verification}</Popup></Marker>:null)}
 </MapContainer>
}
