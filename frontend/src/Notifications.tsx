import {useState} from 'react';
type Notice={id:string;event:string;status:string;mode:string;attempts:number;result_code:string|null;created_at:string};
type Integration={mode:string;configuration_ready:boolean;delivery_callback_enabled:boolean};
export default function Notifications({api,role}:{api:(path:string,body?:object)=>Promise<any>;role:string}){
 const [rows,setRows]=useState<Notice[]>([]),[integration,setIntegration]=useState<Integration|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[detail,setDetail]=useState('');
 async function load(){setRows(await api('/notifications'));setIntegration(await api('/notifications/integration'))}
 async function run(work:()=>Promise<void>){setBusy(true);setError('');try{await work()}catch(e){setError(e instanceof Error?e.message:'Request failed')}finally{setBusy(false)}}
 return <section className="mt-5 border-top pt-4"><h2 className="h4">Communication history</h2><p>SMS alerts prompt a review. They do not verify changes or validate payments. API acceptance does not prove handset delivery.</p>
 <button className="btn btn-outline-secondary" disabled={busy} onClick={()=>void run(load)}>Refresh notifications</button>
 {integration&&<div className="alert alert-info mt-3">Mode: <strong>{integration.mode}</strong>. {integration.mode==='mock'?'Simulation only. No SMS is sent.':integration.mode==='disabled'?'Live SMS is disabled.':integration.configuration_ready?'Credentials configured; delivery still requires an approved AppLink account, source IP and recipient.':'Live configuration is incomplete.'}
 {role==='reviewer'&&integration.configuration_ready&&<button className="btn btn-outline-primary ms-3" disabled={busy} onClick={()=>{if(integration.mode!=='live'||window.confirm('Queue one real SMS test to your provisioned organization contact?'))void run(async()=>{await api('/notifications/test',{});await load()})}}>Queue {integration.mode==='mock'?'mock':'live SMS'} test</button>}</div>}
 {error&&<p role="alert" className="text-danger">{error}</p>}
 <div className="table-responsive"><table className="table"><thead><tr><th>Event</th><th>Mode / status</th><th>Attempts</th><th>Result</th><th>History</th></tr></thead><tbody>{rows.map(r=><tr key={r.id}><td>{r.event}<br/><small>{new Date(r.created_at).toLocaleString()}</small></td><td>{r.mode} / {r.status}{r.status==='MOCK_ACCEPTED'&&<small className="d-block">Simulation; no SMS sent</small>}</td><td>{r.attempts}</td><td>{r.result_code||'—'}</td><td><button className="btn btn-sm btn-outline-secondary" disabled={busy} onClick={()=>void run(async()=>setDetail(JSON.stringify(await api('/notifications/'+r.id+'/events'),null,2)))}>View</button></td></tr>)}</tbody></table></div>{detail&&<pre className="bg-light p-3">{detail}</pre>}</section>
}
