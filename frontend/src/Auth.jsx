import React, {useState} from 'react';
import {motion} from 'motion/react';
import {HeartIcon, ArrowLeftIcon} from '@heroicons/react/24/outline';
import {VStack, HStack} from '@astryxdesign/core/Layout';
import {Grid} from '@astryxdesign/core/Grid';
import {Card} from '@astryxdesign/core/Card';
import {Text, Heading} from '@astryxdesign/core/Text';
import {Button} from '@astryxdesign/core/Button';
import {TextInput} from '@astryxdesign/core/TextInput';
import {Selector} from '@astryxdesign/core/Selector';
import {Banner} from '@astryxdesign/core/Banner';
import {CheckboxInput} from '@astryxdesign/core/CheckboxInput';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import Aurora from './rb/Aurora.jsx';
import BlurText from './rb/BlurText.jsx';
import {api, setToken, EASE, Ecg} from './ui.jsx';

const STAFF = [['Doctors', [['dr.asha.rao', 'Dr. Asha Rao · Dermatology'], ['dr.kabir.nair', 'Dr. Kabir Nair · Dermatology'], ['dr.vikram.shah', 'Dr. Vikram Shah · General medicine'], ['dr.meera.iyer', 'Dr. Meera Iyer · Cardiology']]], ['Reception', [['reception1', 'Reception desk 1'], ['reception2', 'Reception desk 2'], ['reception3', 'Reception desk 3']]], ['Other staff', [['nurse1', 'Nurse'], ['lab1', 'Laboratory technician'], ['pharmacist1', 'Pharmacist'], ['billing1', 'Billing officer'], ['admin1', 'Administrator'], ['sre1', 'Site reliability engineer']]]];
const LABELS = Object.fromEntries(STAFF.flatMap(([, l]) => l));

const NICE = {reception1: 'Reception desk', reception2: 'Reception desk 2', reception3: 'Reception desk 3', nurse1: 'Nurse on duty', lab1: 'Laboratory team', pharmacist1: 'Pharmacy team', billing1: 'Billing team', admin1: 'Administrator', sre1: 'Site reliability', doctor1: 'Dr. Asha Rao', doctor2: 'Dr. Vikram Shah'};
export async function signIn(username, password) {
  const j = await api('/identity/v1/auth/login', {method: 'POST', body: {username, password}});
  setToken(j.access_token); const me = await api('/identity/v1/auth/me');
  let name = LABELS[username]?.split(' · ')[0] || username;
  if (me.role !== 'patient') { try { name = (await api('/ui/me')).name || name; } catch { /* keep */ } }
  if (me.patient_id) { try { name = (await api(`/patient/v1/patients/${me.patient_id}`)).name || username; } catch { /* keep username */ } }
  name = NICE[name] || name;
  return {user: username, name, role: me.role || j.role, patient_id: me.patient_id, staff_id: me.staff_id};
}

function Shell({children, onBack, quote}) {
  return (
    <main className="stage auth">
      <section className="aurora-layer"><Aurora colorStops={['#0E59E2', '#22B4F2', '#2DD4BF']} amplitude={1.1} blend={0.6} speed={0.5} height={0.8} /></section>
      <section className="above auth-grid">
        <section className="ink auth-copy">
          <button className="back" onClick={onBack}><ArrowLeftIcon width={16} height={16} /> Back to home</button>
          <span className="brand"><HeartIcon width={24} height={24} /> CityCare</span>
          <BlurText text={quote} className="h-hero" delay={90} animateBy="words" />
          <p className="lede">Your records, appointments and results in one secure place. Synthetic training data only.</p>
        </section>
        <motion.section className="formwrap" initial={{opacity: 0, y: 24, scale: 0.98}} animate={{opacity: 1, y: 0, scale: 1}} transition={{delay: 0.3, duration: 0.8, ease: EASE}}>{children}</motion.section>
      </section>
      <Ecg className="ecg-login" />
    </main>
  );
}

export function Login({onDone, onBack, onRegister, notice}) {
  const [mode, setMode] = useState('patient'); const [u, setU] = useState(''); const [p, setP] = useState(''); const [su, setSu] = useState(''); const [sp, setSp] = useState('');
  const [err, setErr] = useState(''); const [busy, setBusy] = useState(false);
  const go = async () => { const [uu, pp] = mode === 'patient' ? [u, p] : [su, sp]; if (!uu.trim() || !pp) { setErr(!uu.trim() ? 'Please enter your username.' : 'Please enter your password.'); return; } setBusy(true); setErr(''); try { onDone(await signIn((mode === 'patient' ? u : su).trim().toLowerCase(), mode === 'patient' ? p : sp)); } catch (e) { setErr(/invalid credentials/i.test(e.message) ? 'The username or password is incorrect. Please check both and try again.' : e.message); } setBusy(false); };
  return (
    <Shell onBack={onBack} quote="Welcome back. Your care team is ready.">
      <Card padding={6} elevation="high"><VStack gap={4}>
        <VStack gap={1}><Heading level={3}>Sign in</Heading><Text type="supporting">Patients use their own account. Doctors and staff use their named demo accounts.</Text></VStack>
        <SegmentedControl label="Account type" value={mode} onChange={setMode} layout="fill"><SegmentedControlItem value="patient" label="Patient" /><SegmentedControlItem value="staff" label="Staff" /></SegmentedControl>
        {notice ? <Banner status="success" title={notice} collapsible={false} /> : null}
        {mode === 'patient' ? <><TextInput label="Username" value={u} onChange={setU} placeholder="e.g. ananya.sharma" /><TextInput label="Password" type="password" value={p} onChange={setP} onEnter={go} /></> : <VStack gap={3}><Selector label="Quick fill with a demo account" hasClear value={null} placeholder="Choose a demo account (optional)" options={STAFF.map(([t, l]) => ({type: 'section', title: t, options: l.map(([v, n]) => ({value: v, label: n}))}))} onChange={v => { if (v) { setSu(v); setSp('Passw0rd!'); } }} /><TextInput label="Staff username" value={su} onChange={setSu} placeholder="e.g. dr.asha.rao" /><TextInput label="Password" type="password" value={sp} onChange={setSp} onEnter={go} /></VStack>}
        {err ? <Banner status="error" title="Sign-in failed" description={err} collapsible={false} /> : null}
        <Button label="Sign in" variant="primary" size="lg" isLoading={busy} onClick={go} />
        {mode === 'patient' ? <HStack hAlign="center" gap={1}><Text type="supporting" size="xsm">New to CityCare?</Text><Button label="Create an account" variant="ghost" size="sm" onClick={onRegister} /></HStack> : <Text type="supporting" size="xsm">Administrators can create new doctor and reception accounts from the Staff page.</Text>}
        {mode === 'patient' ? <Text type="supporting" size="xsm">Try ananya.sharma / Passw0rd! (synthetic customer).</Text> : null}
      </VStack></Card>
    </Shell>
  );
}

const normDob = v => { let d = v.trim().replace(/[/.]/g, '-'); const m = d.match(/^(\d{1,2})-(\d{1,2})-(\d{4})$/); if (m) d = `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}`; const y = d.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/); if (y) d = `${y[1]}-${y[2].padStart(2, '0')}-${y[3].padStart(2, '0')}`; return d; };

function validate(f) {
  const e = {}; const dob = normDob(f.dob); const phone = f.phone.replace(/[\s()-]/g, ''); const uname = f.username.trim();
  if (f.name.trim().length < 3) e.name = 'Please enter your full name (at least 3 characters).';
  else if (!/^[A-Za-z][A-Za-z .'-]+$/.test(f.name.trim())) e.name = 'Names can only contain letters, spaces, dots, hyphens and apostrophes. Please remove numbers or symbols.';
  if (!f.dob.trim()) e.dob = 'Please enter your date of birth.';
  else if (!/^\d{4}-\d{2}-\d{2}$/.test(dob) || Number.isNaN(+new Date(dob))) e.dob = 'This date is not valid. Please enter it like 2004-09-28 (year-month-day).';
  else if (new Date(dob) > new Date()) e.dob = 'Date of birth cannot be in the future. Please check the year.';
  else if (new Date().getFullYear() - +dob.slice(0, 4) > 120) e.dob = 'Please check the year of birth, it looks too far in the past.';
  if (!phone) e.phone = 'Please enter your mobile number.';
  else if (!/^\+?\d{7,15}$/.test(phone)) e.phone = 'This number is not valid. Use 7 to 15 digits with an optional + at the start, e.g. +919800000000.';
  if (f.email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(f.email.trim())) e.email = 'This email address does not look right. It should look like name@example.com.';
  if (uname && !/^[A-Za-z0-9._-]{3,30}$/.test(uname)) e.username = 'Use 3 to 30 letters, numbers, dots, hyphens or underscores, with no spaces.';
  if (f.password.length < 8) e.password = 'Your password needs at least 8 characters.';
  if (!/[A-Za-z]/.test(f.password) || !/\d/.test(f.password)) e.password = e.password || 'Use at least one letter and one number so the password is harder to guess.';
  if (!f.consent) e.consent = 'We need your consent to store your details. Please tick this box to continue.';
  return e;
}

export function Register({onDone, onBack, onLogin}) {
  const [f, setF] = useState({name: '', dob: '', phone: '', email: '', username: '', password: '', consent: false}); const [err, setErr] = useState(''); const [fe, setFe] = useState({}); const [busy, setBusy] = useState(false);
  const set = k => v => { setF(o => ({...o, [k]: v})); setFe(o => ({...o, [k]: undefined})); };
  const st = k => (fe[k] ? {type: 'error', message: fe[k]} : undefined);
  const go = async () => {
    setErr(''); const e = validate(f); setFe(e);
    if (Object.keys(e).length) { setErr(`Please correct ${Object.keys(e).length} detail${Object.keys(e).length > 1 ? 's' : ''} marked below and try again.`); return; }
    setBusy(true);
    try {
      const body = {...f, dob: normDob(f.dob), phone: f.phone.replace(/[\s()-]/g, ''), name: f.name.trim(), username: (f.username.trim() || f.name.toLowerCase().replace(/[^a-z]+/g, '.')).toLowerCase().replace(/^\.+|\.+$/g, ''), email: f.email.trim() || null};
      await api('/ui/register', {method: 'POST', body}); onDone(await signIn(body.username, body.password));
    } catch (x) {
      if (/username is taken/i.test(x.message)) setFe({username: 'This username is already taken. Please choose a different one.'});
      if (/already registered/i.test(x.message)) setFe({name: 'A patient with this name, date of birth and phone number is already registered. Please sign in instead.'});
      setErr(x.message);
    }
    setBusy(false);
  };
  return (
    <Shell onBack={onBack} quote="Create your CityCare account in a minute.">
      <Card padding={6} elevation="high"><VStack gap={3}>
        <VStack gap={1}><Heading level={3}>Become a patient</Heading><Text type="supporting">Your details are stored in the hospital's patient registry. Consent is required.</Text></VStack>
        <TextInput label="Full name" value={f.name} onChange={set('name')} placeholder="As on your ID" isRequired status={st('name')} statusVariant="detached" />
        <Grid columns={2} gap={3}><TextInput label="Date of birth" value={f.dob} onChange={set('dob')} placeholder="e.g. 2004-09-28" isRequired status={st('dob')} statusVariant="detached" /><TextInput label="Mobile number" value={f.phone} onChange={set('phone')} placeholder="+919800000000" isRequired status={st('phone')} statusVariant="detached" /></Grid>
        <TextInput label="Email" value={f.email} onChange={set('email')} isOptional status={st('email')} statusVariant="detached" />
        <Grid columns={2} gap={3}><TextInput label="Choose a username" value={f.username} onChange={set('username')} placeholder="firstname.lastname" status={st('username')} statusVariant="detached" /><TextInput label="Password" type="password" value={f.password} onChange={set('password')} onEnter={go} isRequired status={st('password')} statusVariant="detached" /></Grid>
        <CheckboxInput label="I consent to CityCare storing my details to provide care" value={f.consent} onChange={set('consent')} status={st('consent')} />
        {err ? <Banner status="error" title="Could not register" description={err} collapsible={false} /> : null}
        <Button label="Create account" variant="primary" size="lg" isLoading={busy} onClick={go} />
        <HStack hAlign="center" gap={1}><Text type="supporting" size="xsm">Already registered?</Text><Button label="Sign in" variant="ghost" size="sm" onClick={onLogin} /></HStack>
      </VStack></Card>
    </Shell>
  );
}
