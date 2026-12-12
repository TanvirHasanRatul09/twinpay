import {useState} from 'react';
type Props={api:(path:string,body?:object)=>Promise<any>};
export default function CompanyConfirmations({api}:Props){
 const [rows,setRows]=useState<any[]>([]),[detail,setDetail]=useState<any>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 async function work(task:()=>Promise<void>){setBusy(true);setError('');setMessage('');try{await task()}catch(e){setError(e instanceof Error?e.message:'Request failed')}finally{setBusy(false)}}
 async function decide(decision:'CONFIRM'|'DENY'){
  const body=Object.fromEntries(['request_id','change_id','version_id','fingerprint','base_version_id','representative_revision'].map(k=>[k,detail[k]]));
  const result=await api('/company-confirmations/'+detail.id+'/decision',{...body,decision});
  setMessage(result.status==='CONFIRMED'?'Company confirmation committed. Independent approval and activation remain separate.':'Denial committed. This proposal is terminal.');
  setDetail(await api('/company-confirmations/'+detail.id));setRows(await api('/company-confirmations'));
 }
 return <section className="mt-4 border-top pt-4" aria-label="Company confirmation inbox"><h3 className="h4">Company confirmation inbox</h3><p>Only the independently designated representative can Confirm or Deny exact proposed details. Verify a fresh authenticator code above before deciding. SMS alerts, receipts and clicks never count as confirmation. Separate approval and a fresh activation check are required.</p>
 {error&&<p role="alert" className="alert alert-danger">{error}</p>}{message&&<p role="status" className="alert alert-info">{message}</p>}
 <button className="btn btn-outline-primary" disabled={busy} onClick={()=>void work(async()=>{setRows(await api('/company-confirmations'));setDetail(null)})}>Load my confirmation requests</button>
 <ul className="list-group my-3">{rows.map(row=><li className="list-group-item" key={row.id}><button className="btn btn-link" disabled={busy} onClick={()=>void work(async()=>setDetail(await api('/company-confirmations/'+row.id)))}>{row.reference}</button> {row.status} · Expires {new Date(row.expires_at).toLocaleString()}</li>)}</ul>
 {detail&&<article><h4 className="h5">{detail.reference}</h4><p>Requesting party: {detail.requesting_party}<br/>Owner authorized by: {detail.owner_authorized_by}<br/>Source: {detail.origin}<br/>Status: {detail.status}<br/>Expires: {new Date(detail.expires_at).toLocaleString()}</p><p className="small text-break">Version: {detail.version_id}<br/>Base: {detail.base_version_id||'Initial instruction'}<br/>Fingerprint: {detail.fingerprint}<br/>Designation revision: {detail.representative_revision}</p>
 <div className="table-responsive"><table className="table"><thead><tr><th>Bank field</th><th>Current</th><th>Proposed</th></tr></thead><tbody>{Object.keys(detail.proposed).map(key=><tr key={key}><th>{key.replaceAll('_',' ')}</th><td>{detail.current?.[key]??'None'}</td><td>{String(detail.proposed[key])}</td></tr>)}</tbody></table></div>
 <button className="btn btn-primary me-2" disabled={busy||!detail.can_decide} onClick={()=>void work(()=>decide('CONFIRM'))}>Confirm exact proposed details</button><button className="btn btn-danger" disabled={busy||!detail.can_decide} onClick={()=>void work(()=>decide('DENY'))}>Deny this proposal</button></article>}
 </section>
}
