import {useState} from 'react';

type Entry={id:string;actor_email:string;event:string;object_ref:string;created_at:string};
type Api=(path:string,body?:object)=>Promise<any>;
const PAGE_SIZE=50;

export default function AuditHistory({api}:{api:Api}){
 const [rows,setRows]=useState<Entry[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [offset,setOffset]=useState(0),[hasMore,setHasMore]=useState(false),[loaded,setLoaded]=useState(false);
 async function load(nextOffset:number){
  setBusy(true);setError('');
  try{
   const page:Entry[]=await api('/audit?limit='+(PAGE_SIZE+1)+'&offset='+nextOffset);
   setRows(page.slice(0,PAGE_SIZE));setHasMore(page.length>PAGE_SIZE);setOffset(nextOffset);setLoaded(true);
  }catch(e){setError(e instanceof Error?e.message:'Audit history unavailable')}
  finally{setBusy(false)}
 }
 return <section className="mt-5 border-top pt-4"><h2 className="h4">Organization audit history</h2>
  <p className="text-secondary">Reviewer-only application history. SYSTEM identifies automated events. API acceptance and simulated SMS do not prove handset delivery. Detailed provider evidence is in Communication history.</p>
  <button className="btn btn-outline-secondary" disabled={busy} onClick={()=>void load(0)}>Refresh latest history</button>
  {error&&<p role="alert" className="text-danger mt-3">{error}</p>}
  <div className="table-responsive mt-3"><table className="table"><thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Reference</th></tr></thead>
   <tbody>{rows.map(row=><tr key={row.id}><td>{new Date(row.created_at).toLocaleString()}</td><td>{row.actor_email}</td><td>{row.event}</td><td>{row.object_ref}</td></tr>)}</tbody></table></div>
  {loaded&&<div className="d-flex align-items-center flex-wrap gap-3"><button className="btn btn-outline-secondary" disabled={busy||offset===0} onClick={()=>void load(Math.max(0,offset-PAGE_SIZE))}>Newer</button><span role="status">{rows.length?`Records ${offset+1}-${offset+rows.length}`:'No records'}</span><button className="btn btn-outline-secondary" disabled={busy||!hasMore||offset>=10000} onClick={()=>void load(offset+PAGE_SIZE)}>Older</button></div>}
  {loaded&&offset>0&&<p className="small text-secondary mt-2">New activity can shift pages. Refresh latest history to return to the newest events.</p>}
 </section>;
}
