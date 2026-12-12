import { FormEvent, useEffect, useState } from 'react';

type Setup = {secret:string;otpauth_uri:string;expires_at:string};
type Props = {enabled:boolean;stepUpValid:boolean;api:(path:string,body?:object)=>Promise<any>;onIdentity:(identity:any)=>void};

export default function MfaEnrollment({enabled,stepUpValid,api,onIdentity}:Props){
 const [setup,setSetup]=useState<Setup|null>(null),[password,setPassword]=useState(''),[code,setCode]=useState('');
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 useEffect(()=>{
  if(!setup)return;
  const timer=window.setTimeout(()=>{setSetup(null);setCode('');setMessage('Enrollment expired. Start again with your password.');},Math.max(0,Date.parse(setup.expires_at)-Date.now()));
  return()=>window.clearTimeout(timer);
 },[setup]);
 async function submit(event:FormEvent){
  event.preventDefault();setBusy(true);setError('');setMessage('');
  try{
   if(enabled){const result=await api('/auth/step-up',{code});setCode('');onIdentity(result.identity);setMessage('Authenticator verified for this session. Verification grants no additional company permissions.');}
   else if(setup){const result=await api('/auth/mfa/confirm',{code});setSetup(null);setCode('');onIdentity(result.identity);}
   else{setSetup(await api('/auth/mfa/enroll',{password}));}
  }catch(err){setError(err instanceof Error?err.message:'Authenticator request failed');}
  finally{setPassword('');setBusy(false);}
 }
 return <section className="mt-4 login-form" aria-label="Authenticator security">
  <h3 className="h5">{enabled?'Authenticator enabled':'Set up your authenticator'}</h3>
  <p className="small text-secondary">{enabled?'Replacement and recovery are unavailable. Keep your authenticator safe.':'Your current password and a valid authenticator code are required. Setup expires in a few minutes.'}</p>
  {error&&<div className="alert alert-danger" role="alert">{error}</div>}{message&&<p role="status">{message}</p>}
  {enabled&&<p>{stepUpValid?'Recent authenticator verification is active.':'Enter a fresh authenticator code to verify this session.'}</p>}
  {setup&&<div className="border rounded p-3 mb-3"><p>Add this key to an authenticator using TOTP, six digits and a 30 second period. This secret is shown only during setup. Do not share it.</p><label htmlFor="mfa-setup-key" className="form-label">Authenticator setup key</label><input id="mfa-setup-key" className="form-control" readOnly value={setup.secret} autoComplete="off"/><p className="small mt-2">Expires at {new Date(setup.expires_at).toLocaleTimeString()}. MFA stays off until you confirm a code.</p></div>}
  <form onSubmit={submit}>
   {setup||enabled?<><label className="form-label" htmlFor="mfa-code">Six-digit authenticator code</label><input id="mfa-code" className="form-control" required inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" minLength={6} maxLength={6} value={code} onChange={event=>setCode(event.target.value)}/></>:<><label className="form-label" htmlFor="mfa-password">Current password</label><input id="mfa-password" className="form-control" type="password" required maxLength={256} autoComplete="current-password" value={password} onChange={event=>setPassword(event.target.value)}/></>}
   <button className="btn btn-outline-primary mt-3" disabled={busy}>{enabled?'Verify authenticator':setup?'Confirm authenticator':'Start authenticator setup'}</button>
  </form>
  <p className="small text-secondary mt-2">MFA alone does not grant company access. Each code is accepted once; wait for a new code after confirmation.</p>
 </section>;
}
