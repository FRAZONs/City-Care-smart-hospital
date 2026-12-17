import React, {useEffect, useMemo, useRef, useState} from 'react';
import {motion, AnimatePresence} from 'motion/react';
import {VStack, HStack} from '@astryxdesign/core/Layout';
import {Grid} from '@astryxdesign/core/Grid';
import {Card} from '@astryxdesign/core/Card';
import {Text, Heading} from '@astryxdesign/core/Text';
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {TextInput} from '@astryxdesign/core/TextInput';
import {Selector} from '@astryxdesign/core/Selector';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {Table} from '@astryxdesign/core/Table';
import {Banner} from '@astryxdesign/core/Banner';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {api, useLive, usePatientNames, PageHeader, Reveal, Panel, Stat, Avatar, SkeletonRows, prettySlot, title, toast, EASE} from './ui.jsx';

const TONE = {waiting: 'warning', called: 'info', done: 'success', skipped: 'neutral', open: 'warning', in_progress: 'info', approved: 'success', pending_review: 'warning', rejected: 'error',
  urgent: 'error', high: 'warning', normal: 'neutral', low: 'neutral', active: 'success', booked: 'info', checked_in: 'success', cancelled: 'error', no_show: 'error', completed: 'success'};
const tone = v => TONE[v] || 'neutral';
const money = n => `₹${Number(n || 0).toLocaleString('en-IN', {maximumFractionDigits: 0})}`;
const localDay = (off = 0) => { const d = new Date(); d.setDate(d.getDate() + off); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };

export function useDoctors() {
  const [m, setM] = useState({});
  useEffect(() => { api('/doctor_staff/v1/doctors').then(l => setM(Object.fromEntries(l.map(d => [d.id, d])))).catch(() => {}); }, []);
  return m;
}

const run = async (path, ok, after) => { try { await api(path, {method: 'POST', body: {}}); if (ok) toast(ok); if (after) await after(); } catch (e) { toast('That did not work', e.message); } };

/* ---------------- OPD queue ---------------- */
export function Queue({me}) {
  const names = usePatientNames(); const docs = useDoctors(); const {rows, reload} = useLive('/queue/v1/queue', 2500);
  const lanes = useMemo(() => { const m = {}; (rows || []).forEach(t => { (m[t.doctor_id] = m[t.doctor_id] || []).push(t); }); return m; }, [rows]);
  const act = (id, what, msg) => run(`/queue/v1/tokens/${id}/${what}`, msg, reload);
  const canCall = ['doctor', 'receptionist', 'administrator'].includes(me.role); const canDone = ['doctor', 'administrator'].includes(me.role);
  const waiting = (rows || []).filter(t => t.status === 'waiting').length; const serving = (rows || []).filter(t => t.status === 'called').length;
  return (
    <VStack gap={4}>
      <PageHeader eyebrow="Outpatient" title="Patient queue" desc="Reception checks a patient in and a token appears here for the doctor and the nurses at once. The doctor calls the next patient with one click." />
      <Reveal><Grid columns={{minWidth: 200}} gap={3}><Stat label="Waiting" value={waiting} hint="checked in, not yet called" /><Stat label="In consultation" value={serving} hint="called by a doctor" /><Stat label="Doctors with a queue" value={Object.keys(lanes).length} /></Grid></Reveal>
      {!rows ? <Panel title="Queue"><SkeletonRows n={3} /></Panel> : !Object.keys(lanes).length ? <Panel title="Queue"><EmptyState title="Nobody is waiting" description="When reception checks a patient in, their token shows up here instantly." /></Panel> :
        <Reveal delay={0.1}><Grid columns={{minWidth: 380}} gap={3}>{Object.entries(lanes).map(([did, list]) => {
          const first = list.find(t => t.status === 'waiting'); const now = list.find(t => t.status === 'called');
          return (
            <Panel key={did} title={docs[did]?.name || did} desc={title(docs[did]?.department || '')}
              actions={canCall && first && !now ? <Button label="Call next" size="sm" variant="primary" onClick={() => act(first.id, 'call', `Calling token ${first.number}`)} /> : <Badge label={now ? `Now serving #${now.number}` : `${list.length} waiting`} variant={now ? 'info' : 'neutral'} />}>
              <ul className="feed"><AnimatePresence initial={false}>{list.map(t => (
                <motion.li key={t.id} layout initial={{opacity: 0, y: -8}} animate={{opacity: 1, y: 0}} exit={{opacity: 0, x: 30}} transition={{duration: 0.35, ease: EASE}}>
                  <span className={`tokenno ${t.status}`}>{t.number}</span>
                  <span className="grow"><b>{names[t.patient_id] || t.patient_id}</b><em>Checked in {prettySlot(t.issued_at)}</em></span>
                  <Badge label={title(t.status)} variant={tone(t.status)} />
                  {canCall && t.status === 'waiting' ? <Button label="Skip" size="sm" variant="ghost" onClick={() => act(t.id, 'skip', 'Patient skipped')} /> : null}
                  {canCall && t.status === 'waiting' && !now ? <Button label="Call" size="sm" variant="primary" onClick={() => act(t.id, 'call', `Calling token ${t.number}`)} /> : null}
                  {canDone && t.status === 'called' ? <Button label="Complete" size="sm" variant="primary" onClick={() => act(t.id, 'complete', 'Consultation completed')} /> : null}
                </motion.li>))}</AnimatePresence></ul>
            </Panel>);
        })}</Grid></Reveal>}
    </VStack>
  );
}

export function MyToken() {
  const {rows} = useLive('/queue/v1/my', 3000); const docs = useDoctors();
  if (!rows || !rows.length) return null;
  const t = rows[0];
  return (
    <Reveal delay={0.05}><Panel title="You are checked in" desc="Your place in the queue updates live">
      <HStack gap={4}><span className={`tokenno big ${t.status}`}>{t.number}</span>
        <VStack gap={1} hAlign="start"><Heading level={3}>{t.status === 'called' ? 'The doctor is ready for you' : t.ahead === 0 ? 'You are next' : `${t.ahead} ${t.ahead === 1 ? 'patient' : 'patients'} ahead of you`}</Heading>
          <Text type="supporting">{docs[t.doctor_id]?.name || 'Your doctor'} · token {t.number}</Text></VStack></HStack>
    </Panel></Reveal>
  );
}

/* ---------------- Insurance ---------------- */
export function Insurance({me}) {
  const names = usePatientNames(); const staff = ['billing_officer', 'administrator'].includes(me.role);
  const pol = useLive('/insurance/v1/policies', 5000); const cl = useLive('/insurance/v1/claims', 3000);
  const [f, setF] = useState({patient: '', description: '', amount: ''}); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false);
  const label = id => names[id] || id;
  const opts = (pol.rows || []).map(p => ({value: p.patient_id, label: `${label(p.patient_id)} · ${p.insurer}`}));
  const claims = cl.rows || [];
  const submit = async () => {
    const amt = parseFloat(f.amount); const e = !f.patient ? 'Choose the patient.' : f.description.trim().length < 3 ? 'Describe the service, for example "Consultation".' : !(amt > 0) ? 'Enter an amount greater than zero.' : '';
    setErr(e); if (e) return; setBusy(true);
    try { const r = await api('/insurance/v1/claims', {method: 'POST', body: {patient_id: f.patient, description: f.description.trim(), amount: amt}}); toast(`Claim ${r.status === 'approved' ? 'approved' : r.status === 'rejected' ? 'rejected' : 'sent for review'}`, r.reason); setF(o => ({...o, description: '', amount: ''})); await cl.reload(); } catch (x) { setErr(x.message); }
    setBusy(false);
  };
  const decideBody = async (id, approve) => { try { await api(`/insurance/v1/claims/${id}/decision`, {method: 'POST', body: {approve, reason: ''}}); toast(approve ? 'Claim approved' : 'Claim rejected'); await cl.reload(); } catch (e) { toast('That did not work', e.message); } };
  const cols = [
    ...(me.role === 'patient' ? [] : [{key: 'patient_id', header: 'Patient', renderCell: r => <HStack gap={2}><Avatar name={label(r.patient_id)} /><Text weight="medium">{label(r.patient_id)}</Text></HStack>}]),
    {key: 'description', header: 'Service', renderCell: r => <VStack gap={0} hAlign="start"><Text weight="medium">{r.description}</Text><Text type="supporting" size="xsm">{r.reason}</Text></VStack>}, {key: 'amount', header: 'Billed', renderCell: r => <Text>{money(r.amount)}</Text>},
    {key: 'payable', header: 'Insurer pays', renderCell: r => <Text weight="medium">{money(r.payable)}</Text>}, {key: 'status', header: 'Status', renderCell: r => <Badge label={title(r.status)} variant={tone(r.status)} />},
    ...(me.role === 'administrator' ? [{key: 'a', header: '', width: 190, renderCell: r => r.status === 'pending_review' ? <HStack gap={1}><Button label="Approve" size="sm" variant="primary" onClick={() => decideBody(r.id, true)} /><Button label="Reject" size="sm" variant="ghost" onClick={() => decideBody(r.id, false)} /></HStack> : null}] : []),
  ];
  return (
    <VStack gap={4}>
      <PageHeader eyebrow={me.role === 'patient' ? 'Your cover' : 'Revenue cycle'} title="Insurance" desc={me.role === 'patient' ? 'Your policy, how much cover is left, and the status of every claim.' : 'Small claims within cover are approved automatically. Anything larger goes to an administrator for review.'} />
      <Reveal><Grid columns={{minWidth: 200}} gap={3}>
        {me.role === 'patient' ? (pol.rows || []).slice(0, 1).map(p => <React.Fragment key={p.id}><Stat label="Cover remaining" value={Math.round(p.remaining)} hint={`${p.insurer} · ${p.policy_no}`} /><Stat label="Co-pay" value={p.copay_pct} suffix="%" hint="you pay per claim" /></React.Fragment>) : null}
        <Stat label="Claims" value={claims.length} /><Stat label="Approved" value={claims.filter(c => c.status === 'approved').length} /><Stat label="Needs review" value={claims.filter(c => c.status === 'pending_review').length} />
      </Grid></Reveal>
      <Reveal delay={0.1}><VStack gap={3}>
        {staff ? <Panel title="Submit a claim" desc="Checked against the patient's policy straight away">
          <VStack gap={3}>
            <Selector label="Patient" options={opts} value={f.patient} onChange={v => setF(o => ({...o, patient: v}))} placeholder="Choose a patient" />
            <TextInput label="Service" value={f.description} onChange={v => setF(o => ({...o, description: v}))} placeholder="e.g. Cardiology consultation" />
            <TextInput label="Amount (₹)" value={f.amount} onChange={v => setF(o => ({...o, amount: v.replace(/[^0-9.]/g, '')}))} placeholder="e.g. 1500" />
            {err ? <Banner status="error" title="Please check the details" description={err} collapsible={false} /> : null}
            <Button label="Submit claim" variant="primary" size="lg" isLoading={busy} onClick={submit} />
          </VStack></Panel> : null}
        <Panel title="Claims" desc="Newest first">{!cl.rows ? <SkeletonRows n={3} /> : claims.length ? <Table data={claims} columns={cols} idKey="id" hasHover /> : <EmptyState title="No claims yet" description="Claims will be listed here." />}</Panel>
      </VStack></Reveal>
    </VStack>
  );
}

/* ---------------- Care tasks and handover ---------------- */
const WARDS = [['general', 'General ward'], ['icu', 'ICU'], ['maternity', 'Maternity'], ['pediatrics', 'Paediatrics']];
export function CareTasks({me}) {
  const names = usePatientNames(); const t = useLive('/care_tasks/v1/tasks', 3000); const h = useLive('/care_tasks/v1/handover', 6000);
  const [f, setF] = useState({patient: '', ward: 'general', title: '', priority: 'normal'}); const [note, setNote] = useState({ward: 'general', summary: ''}); const [err, setErr] = useState('');
  const nurse = me.role === 'nurse' || me.role === 'administrator'; const rows = t.rows || [];
  const add = async () => {
    const e = !f.patient ? 'Choose the patient.' : f.title.trim().length < 3 ? 'Describe the task in a few words.' : ''; setErr(e); if (e) return;
    try { await api('/care_tasks/v1/tasks', {method: 'POST', body: {patient_id: f.patient, ward: f.ward, title: f.title.trim(), priority: f.priority}}); toast('Task assigned', 'The ward nurses can see it now.'); setF(o => ({...o, title: ''})); await t.reload(); } catch (x) { setErr(x.message); }
  };
  const leave = async () => { if (note.summary.trim().length < 3) { toast('Write a short note first'); return; } try { await api('/care_tasks/v1/handover', {method: 'POST', body: {ward: note.ward, summary: note.summary.trim()}}); toast('Handover note saved'); setNote(o => ({...o, summary: ''})); await h.reload(); } catch (x) { toast('That did not work', x.message); } };
  const col = (status, label) => (
    <Panel title={label} desc={`${rows.filter(r => r.status === status).length} task(s)`}>
      {!t.rows ? <SkeletonRows n={2} /> : rows.filter(r => r.status === status).length ? <ul className="feed"><AnimatePresence initial={false}>{rows.filter(r => r.status === status).map(r => (
        <motion.li key={r.id} layout initial={{opacity: 0, y: -8}} animate={{opacity: 1, y: 0}} exit={{opacity: 0}} transition={{duration: 0.35, ease: EASE}}>
          <Avatar name={names[r.patient_id] || 'P'} /><span className="grow"><b>{r.title}</b><em>{names[r.patient_id] || r.patient_id} · {title(r.ward)}</em></span>
          <Badge label={title(r.priority)} variant={tone(r.priority)} />
          {nurse && r.status === 'open' ? <Button label="Start" size="sm" variant="ghost" onClick={() => run(`/care_tasks/v1/tasks/${r.id}/start`, 'Task started', t.reload)} /> : null}
          {nurse && r.status !== 'done' ? <Button label="Done" size="sm" variant="primary" onClick={() => run(`/care_tasks/v1/tasks/${r.id}/complete`, 'Task completed', t.reload)} /> : null}
        </motion.li>))}</AnimatePresence></ul> : <Text type="supporting" size="xsm">Nothing here.</Text>}
    </Panel>);
  return (
    <VStack gap={4}>
      <PageHeader eyebrow="Wards" title="Care tasks and handover" desc="Doctors assign work to the ward, nurses tick it off and leave a note for the next shift." />
      <Reveal><Grid columns={{minWidth: 200}} gap={3}><Stat label="Open" value={rows.filter(r => r.status === 'open').length} /><Stat label="In progress" value={rows.filter(r => r.status === 'in_progress').length} /><Stat label="Urgent open" value={rows.filter(r => r.status !== 'done' && r.priority === 'urgent').length} /></Grid></Reveal>
      <Reveal delay={0.1}><Grid columns={{minWidth: 380}} gap={3}>
        <Panel title="Assign a task" desc="Appears on the nurses' board immediately"><VStack gap={3}>
          <Selector label="Patient" options={Object.entries(names).map(([v, l]) => ({value: v, label: l}))} value={f.patient} onChange={v => setF(o => ({...o, patient: v}))} placeholder="Choose a patient" />
          <Grid columns={2} gap={3}><Selector label="Ward" options={WARDS.map(([v, l]) => ({value: v, label: l}))} value={f.ward} onChange={v => setF(o => ({...o, ward: v}))} /><Selector label="Priority" options={['low', 'normal', 'high', 'urgent'].map(v => ({value: v, label: title(v)}))} value={f.priority} onChange={v => setF(o => ({...o, priority: v}))} /></Grid>
          <TextInput label="Task" value={f.title} onChange={v => setF(o => ({...o, title: v}))} placeholder="e.g. Check vitals every 4 hours" />
          {err ? <Banner status="error" title="Please check the details" description={err} collapsible={false} /> : null}
          <Button label="Assign task" variant="primary" size="lg" onClick={add} /></VStack></Panel>
        <Panel title="Shift handover" desc="Latest notes from every ward">
          {me.role === 'nurse' ? <VStack gap={2}><Grid columns={2} gap={3}><Selector label="Ward" options={WARDS.map(([v, l]) => ({value: v, label: l}))} value={note.ward} onChange={v => setNote(o => ({...o, ward: v}))} /><TextInput label="Note for the next shift" value={note.summary} onChange={v => setNote(o => ({...o, summary: v}))} placeholder="e.g. Bed 3 needs fluids at 18:00" /></Grid><Button label="Save handover note" variant="primary" onClick={leave} /></VStack> : null}
          {!h.rows ? <SkeletonRows n={2} /> : h.rows.length ? <ul className="feed">{h.rows.slice(0, 4).map(x => <li key={x.id}><span className="grow"><b>{title(x.ward)}</b><em>{x.summary}</em></span><Text type="supporting" size="xsm">{x.by}</Text></li>)}</ul> : <Text type="supporting" size="xsm">No handover notes yet.</Text>}
        </Panel>
      </Grid></Reveal>
      <Reveal delay={0.15}><Grid columns={{minWidth: 480}} gap={3}>{col('open', 'To do')}{col('in_progress', 'In progress')}{col('done', 'Done')}</Grid></Reveal>
    </VStack>
  );
}

/* ---------------- Service desk (lab, pharmacy, housekeeping requests) ---------------- */
export function Requests({me}) {
  const r = useLive('/requests/v1/requests', 3000); const rows = r.rows || [];
  const [f, setF] = useState({to: 'lab', item: '', urgency: 'normal', note: ''}); const [err, setErr] = useState('');
  const creator = ['doctor', 'nurse', 'receptionist', 'administrator'].includes(me.role); const handler = ['lab_technician', 'pharmacist', 'administrator'].includes(me.role);
  const send = async () => { if (f.item.trim().length < 3) { setErr('Say what you need, for example "Urgent CBC for bed 3".'); return; } setErr(''); try { await api('/requests/v1/requests', {method: 'POST', body: {...f, item: f.item.trim()}}); toast('Request sent', `${title(f.to)} has been notified.`); setF(o => ({...o, item: '', note: ''})); await r.reload(); } catch (x) { setErr(x.message); } };
  return (
    <VStack gap={4}>
      <PageHeader eyebrow="Service desk" title="Requests" desc={handler ? 'Requests addressed to your team. Accept one to let the sender know it is being handled.' : 'Ask the laboratory, pharmacy or support teams for something. They see it the moment you send it.'} />
      <Reveal><Grid columns={{minWidth: 200}} gap={3}><Stat label="Open" value={rows.filter(x => x.status === 'open').length} /><Stat label="In progress" value={rows.filter(x => x.status === 'in_progress').length} /><Stat label="Urgent" value={rows.filter(x => x.status !== 'done' && x.urgency === 'urgent').length} /></Grid></Reveal>
      <Reveal delay={0.1}><Grid columns={{minWidth: creator ? 400 : 800}} gap={3}>
        {creator ? <Panel title="New request"><VStack gap={3}>
          <Grid columns={2} gap={3}><Selector label="Send to" options={[['lab', 'Laboratory'], ['pharmacy', 'Pharmacy'], ['housekeeping', 'Housekeeping'], ['biomedical', 'Biomedical']].map(([v, l]) => ({value: v, label: l}))} value={f.to} onChange={v => setF(o => ({...o, to: v}))} /><Selector label="Urgency" options={[{value: 'normal', label: 'Normal'}, {value: 'urgent', label: 'Urgent'}]} value={f.urgency} onChange={v => setF(o => ({...o, urgency: v}))} /></Grid>
          <TextInput label="What do you need?" value={f.item} onChange={v => setF(o => ({...o, item: v}))} placeholder="e.g. Urgent CBC for bed 3" />
          <TextInput label="Note (optional)" value={f.note} onChange={v => setF(o => ({...o, note: v}))} />
          {err ? <Banner status="error" title="Please check the details" description={err} collapsible={false} /> : null}
          <Button label="Send request" variant="primary" size="lg" onClick={send} /></VStack></Panel> : null}
        <Panel title={handler ? 'Incoming requests' : 'Your requests'}>{!r.rows ? <SkeletonRows n={3} /> : rows.length ? <Table data={rows} idKey="id" hasHover columns={[
          {key: 'item', header: 'Request', renderCell: x => <VStack gap={0} hAlign="start"><Text weight="medium">{x.item}</Text><Text type="supporting" size="xsm">{x.note || `From ${x.from_user}`}</Text></VStack>},
          {key: 'to', header: 'To', renderCell: x => <Text>{title(x.to)}</Text>}, {key: 'urgency', header: 'Urgency', renderCell: x => <Badge label={title(x.urgency)} variant={tone(x.urgency)} />},
          {key: 'status', header: 'Status', renderCell: x => <Badge label={title(x.status)} variant={tone(x.status)} />},
          ...(handler ? [{key: 'a', header: '', width: 170, renderCell: x => x.status === 'done' ? null : <HStack gap={1}>{x.status === 'open' ? <Button label="Accept" size="sm" variant="ghost" onClick={() => run(`/requests/v1/requests/${x.id}/accept`, 'Request accepted', r.reload)} /> : null}<Button label="Complete" size="sm" variant="primary" onClick={() => run(`/requests/v1/requests/${x.id}/complete`, 'Request completed', r.reload)} /></HStack>}] : [])]} /> : <EmptyState title="No requests" description="Requests will appear here." />}</Panel>
      </Grid></Reveal>
    </VStack>
  );
}

/* ---------------- Feedback ---------------- */
export function Feedback({me}) {
  const admin = me.role === 'administrator'; const fb = useLive('/feedback/v1/feedback', 5000); const sm = useLive(admin ? '/feedback/v1/summary' : '/ui/me', 8000);
  const [f, setF] = useState({rating: '5', category: 'service', comment: ''}); const [sent, setSent] = useState(false); const [err, setErr] = useState('');
  const send = async () => { setErr(''); try { await api('/feedback/v1/feedback', {method: 'POST', body: {rating: +f.rating, category: f.category, comment: f.comment}}); setSent(true); setF(o => ({...o, comment: ''})); toast('Thank you', 'Your feedback reaches the hospital administrators.'); await fb.reload(); setTimeout(() => setSent(false), 4000); } catch (x) { setErr(x.message); } };
  const cats = ['service', 'doctor', 'reception', 'facilities', 'billing', 'other'];
  return (
    <VStack gap={4}>
      <PageHeader eyebrow={admin ? 'Quality' : 'Your voice'} title={admin ? 'Patient feedback' : 'Share your feedback'} desc={admin ? 'Ratings and comments patients leave after a visit.' : 'Tell us how your visit went. It takes ten seconds.'} />
      {admin ? <Reveal><Grid columns={{minWidth: 200}} gap={3}><Stat label="Responses" value={sm.rows?.count || 0} /><Stat label="Average rating" value={Math.round((sm.rows?.average || 0) * 10) / 10} suffix=" / 5" /></Grid></Reveal> : null}
      <Reveal delay={0.1}><Grid columns={{minWidth: 420}} gap={3}>
        {!admin ? <Panel title="How was your visit?"><VStack gap={3}>
          <SegmentedControl label="Rating" value={f.rating} onChange={v => setF(o => ({...o, rating: v}))} layout="fill">{[1, 2, 3, 4, 5].map(n => <SegmentedControlItem key={n} value={String(n)} label={'★'.repeat(n)} />)}</SegmentedControl>
          <Selector label="About" options={cats.map(v => ({value: v, label: title(v)}))} value={f.category} onChange={v => setF(o => ({...o, category: v}))} />
          <TextInput label="Comment (optional)" value={f.comment} onChange={v => setF(o => ({...o, comment: v.slice(0, 500)}))} placeholder="What went well, or what could be better?" />
          {err ? <Banner status="error" title="Could not send" description={err} collapsible={false} /> : null}{sent ? <Banner status="success" title="Thank you for your feedback" collapsible={false} /> : null}
          <Button label="Send feedback" variant="primary" size="lg" onClick={send} /></VStack></Panel> : null}
        <Panel title={admin ? 'Recent comments' : 'Your previous feedback'}>{!fb.rows ? <SkeletonRows n={3} /> : fb.rows.length ? <ul className="feed">{fb.rows.slice(0, 8).map(x => <li key={x.id}><Badge label={`${'★'.repeat(x.rating)}`} variant={x.rating >= 4 ? 'success' : x.rating === 3 ? 'warning' : 'error'} /><span className="grow"><b>{title(x.category)}</b><em>{x.comment || 'No comment'}</em></span></li>)}</ul> : <EmptyState title="No feedback yet" description="Responses will appear here." />}</Panel>
      </Grid></Reveal>
    </VStack>
  );
}

/* ---------------- Day view (administrator: every doctor, one day) ---------------- */
export function DayView() {
  const names = usePatientNames(); const docs = useDoctors(); const {rows} = useLive('/appointment/v1/appointments', 3000);
  const [day, setDay] = useState(localDay(0)); const [d, setD] = useState('today');
  const pick = v => { setD(v); setDay(localDay(v === 'yesterday' ? -1 : v === 'tomorrow' ? 1 : 0)); };
  const list = (rows || []).filter(a => String(a.slot).slice(0, 10) === day).sort((a, b) => a.slot.localeCompare(b.slot));
  const by = {}; list.forEach(a => { (by[a.doctor_id] = by[a.doctor_id] || []).push(a); });
  return (
    <VStack gap={4}>
      <PageHeader eyebrow="Administration" title="Day view" desc="Every appointment for the day across all doctors, including the ones the AI concierge booked." actions={<SegmentedControl label="Day" value={d} onChange={pick}><SegmentedControlItem value="yesterday" label="Yesterday" /><SegmentedControlItem value="today" label="Today" /><SegmentedControlItem value="tomorrow" label="Tomorrow" /></SegmentedControl>} />
      <Reveal><Grid columns={{minWidth: 200}} gap={3}><Stat label="Appointments" value={list.length} hint={day} /><Stat label="Doctors with patients" value={Object.keys(by).length} /><Stat label="Booked by AI concierge" value={list.filter(a => a.channel === 'agent').length} /><Stat label="Checked in" value={list.filter(a => a.status === 'checked_in').length} /></Grid></Reveal>
      {!rows ? <Panel title="Appointments"><SkeletonRows n={4} /></Panel> : !list.length ? <Panel title="Appointments"><EmptyState title="No appointments on this day" description="Try tomorrow, or book one as a patient to see it appear here." /></Panel> :
        <Reveal delay={0.1}><Grid columns={{minWidth: 440}} gap={3}>{Object.entries(by).map(([did, l]) => (
          <Panel key={did} title={docs[did]?.name || did} desc={`${title(docs[did]?.department || '')} · ${l.length} appointment${l.length === 1 ? '' : 's'}`}>
            <ul className="feed">{l.map(a => <li key={a.id}><Avatar name={names[a.patient_id] || 'P'} /><span className="grow"><b>{names[a.patient_id] || a.patient_id}</b><em>{prettySlot(a.slot)}</em></span><Badge label={a.channel === 'agent' ? 'AI concierge' : title(a.channel)} variant={a.channel === 'agent' ? 'info' : 'neutral'} /><Badge label={title(a.status)} variant={tone(a.status)} /></li>)}</ul>
          </Panel>))}</Grid></Reveal>}
    </VStack>
  );
}

/* ---------------- Agent memory chip ---------------- */
export function MemoryChip() {
  const {rows, reload} = useLive('/ui/memory', 5000); const f = rows?.facts || {}; const items = [f.last_department && `Department: ${title(f.last_department)}`, f.last_doctor && `Doctor: ${f.last_doctor}`, f.last_patient && `Last patient: ${f.last_patient}`].filter(Boolean);
  const forget = async () => { try { await api('/ui/memory', {method: 'DELETE'}); toast('Memory cleared', 'The assistant has forgotten your earlier chats.'); await reload(); } catch (e) { toast('That did not work', e.message); } };
  return (
    <Reveal delay={0.1}><Panel title="What the assistant remembers" desc="Kept only for you, used to make follow-up questions easier" actions={items.length || rows?.turns_remembered ? <Button label="Forget everything" size="sm" variant="ghost" onClick={forget} /> : null}>
      {items.length ? <span className="chips">{items.map(i => <Badge key={i} label={i} variant="info" />)}</span> : <Text type="supporting" size="xsm">Nothing yet. After you book or look someone up, the assistant remembers it for next time, and you can erase it here at any time.</Text>}
    </Panel></Reveal>
  );
}

/* ---------------- Command palette (Ctrl+K) ---------------- */
export function CommandPalette({pages, onGo, onClose}) {
  const [q, setQ] = useState(''); const [i, setI] = useState(0); const ref = useRef(null);
  const list = pages.filter(p => `${p.label} ${p.group}`.toLowerCase().includes(q.toLowerCase()));
  useEffect(() => { ref.current?.focus(); }, []); useEffect(() => setI(0), [q]);
  const key = e => { if (e.key === 'Escape') onClose(); else if (e.key === 'ArrowDown') { e.preventDefault(); setI(x => Math.min(x + 1, list.length - 1)); } else if (e.key === 'ArrowUp') { e.preventDefault(); setI(x => Math.max(x - 1, 0)); } else if (e.key === 'Enter' && list[i]) { onGo(list[i].id); onClose(); } };
  return (
    <motion.section className="cmdk-back" initial={{opacity: 0}} animate={{opacity: 1}} exit={{opacity: 0}} onClick={onClose}>
      <motion.section className="cmdk" role="dialog" aria-label="Go to page" initial={{opacity: 0, y: -12, scale: 0.98}} animate={{opacity: 1, y: 0, scale: 1}} transition={{duration: 0.25, ease: EASE}} onClick={e => e.stopPropagation()}>
        <input ref={ref} value={q} onChange={e => setQ(e.target.value)} onKeyDown={key} placeholder="Jump to a page…" aria-label="Search pages" />
        <ul>{list.map((p, n) => <li key={p.id} className={n === i ? 'on' : ''} onMouseEnter={() => setI(n)} onClick={() => { onGo(p.id); onClose(); }}>{p.icon}<span>{p.label}</span><em>{p.group}</em></li>)}{!list.length ? <li className="none">No page matches</li> : null}</ul>
        <footer><kbd>↑</kbd><kbd>↓</kbd> to move <kbd>Enter</kbd> to open <kbd>Esc</kbd> to close</footer>
      </motion.section>
    </motion.section>
  );
}
