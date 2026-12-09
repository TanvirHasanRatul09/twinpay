import {useState} from 'react';

type Entry={id:string;actor_email:string;event:string;object_ref:string;created_at:string};
type Api=(path:string,body?:object)=>Promise<any>;

export default function AuditHistory({api}:{api:Api}){
 const [rows,setRows]=useState<Entry[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 async function refresh(){
  setBusy(true);setError('');
  try{setRows(await api('/audit'))}catch(e){setError(e instanceof Error?e.message:'Audit history unavailable')}
  finally{setBusy(false)}
 }
 return <section className="mt-5 border-top pt-4"><h2 className="h4">Organization audit history</h2>
  <p className="text-secondary">Reviewer-only record of application actions. Notification delivery attempts are shown separately in Communication history.</p>
  <button className="btn btn-outline-secondary" disabled={busy} onClick={()=>void refresh()}>Refresh audit history</button>
  {error&&<p role="alert" className="text-danger mt-3">{error}</p>}
  <div className="table-responsive mt-3"><table className="table"><thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Reference</th></tr></thead>
   <tbody>{rows.map(row=><tr key={row.id}><td>{new Date(row.created_at).toLocaleString()}</td><td>{row.actor_email}</td><td>{row.event}</td><td>{row.object_ref}</td></tr>)}</tbody></table></div>
 </section>;
}
