import React, {useEffect, useRef, useState} from 'react';
import {motion, AnimatePresence} from 'motion/react';
import {AppShell} from '@astryxdesign/core/AppShell';
import {SideNav, SideNavItem, SideNavSection} from '@astryxdesign/core/SideNav';
import {TopNav} from '@astryxdesign/core/TopNav';
import {Layout, LayoutContent, VStack, HStack} from '@astryxdesign/core/Layout';
import {Grid} from '@astryxdesign/core/Grid';
import {Card} from '@astryxdesign/core/Card';
import {Text, Heading} from '@astryxdesign/core/Text';
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {TextInput} from '@astryxdesign/core/TextInput';
import {Selector} from '@astryxdesign/core/Selector';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {Table} from '@astryxdesign/core/Table';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Banner} from '@astryxdesign/core/Banner';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {HeartIcon, HomeIcon, SparklesIcon, CalendarDaysIcon, CheckBadgeIcon, BuildingOffice2Icon, BeakerIcon, ShoppingBagIcon, BanknotesIcon, UsersIcon, ChartBarIcon, ArrowRightOnRectangleIcon, ClipboardDocumentCheckIcon, CalendarIcon, UserPlusIcon, PresentationChartLineIcon} from '@heroicons/react/24/outline';
import Aurora from './rb/Aurora.jsx';
import BlurText from './rb/BlurText.jsx';
import CountUp from './rb/CountUp.jsx';
import Home from './Home.jsx';
import {Login, Register} from './Auth.jsx';
import Concierge from './Concierge.jsx';
import StaffAssistant from './StaffAssistant.jsx';
import {Queue, MyToken, Insurance, CareTasks, Requests, Feedback, DayView, MemoryChip, CommandPalette} from './Pages2.jsx';
import {QueueListIcon, ShieldCheckIcon, ClipboardDocumentListIcon, InboxStackIcon, ChatBubbleLeftRightIcon, Squares2X2Icon, MagnifyingGlassIcon} from '@heroicons/react/24/outline';
import {rawText, toast, api, setToken, EASE, Reveal, Ecg, PageHeader, Stat, Gauge, Panel, Load, Data, useLive, usePatientNames, Avatar, prettySlot, title, variantFor} from './ui.jsx';

const ic = C => <C width={20} height={20} />;
const PAGES = [
  {id: 'overview', label: 'Overview', icon: ic(HomeIcon), group: 'Care', roles: '*'},
  {id: 'staffai', label: 'Assistant', icon: ic(SparklesIcon), group: 'Care', roles: ['doctor', 'receptionist', 'administrator']},
  {id: 'assistant', label: 'Concierge', icon: ic(SparklesIcon), group: 'Care', roles: ['patient']},
  {id: 'frontdesk', label: 'Front desk', icon: ic(ClipboardDocumentCheckIcon), group: 'Care', roles: ['receptionist', 'administrator']},
  {id: 'schedule', label: 'My schedule', icon: ic(CalendarIcon), group: 'Care', roles: ['doctor']},
  {id: 'appointments', label: 'Appointments', icon: ic(CalendarDaysIcon), group: 'Care', roles: ['patient', 'receptionist', 'nurse', 'administrator']},
  {id: 'patients', label: 'Patients', icon: ic(UsersIcon), group: 'Care', roles: ['receptionist', 'doctor', 'nurse']},
  {id: 'approvals', label: 'Approvals', icon: ic(CheckBadgeIcon), group: 'Clinical', roles: ['doctor', 'nurse', 'lab_technician', 'pharmacist', 'billing_officer', 'administrator']},
  {id: 'beds', label: 'Beds and wards', icon: ic(BuildingOffice2Icon), group: 'Clinical', roles: ['nurse', 'doctor', 'administrator']},
  {id: 'labs', label: 'Laboratory', icon: ic(BeakerIcon), group: 'Clinical', roles: ['lab_technician', 'doctor', 'nurse', 'administrator']},
  {id: 'pharmacy', label: 'Pharmacy', icon: ic(ShoppingBagIcon), group: 'Clinical', roles: ['pharmacist', 'doctor', 'administrator']},
  {id: 'queue', label: 'Patient queue', icon: ic(QueueListIcon), group: 'Care', roles: ['receptionist', 'doctor', 'nurse', 'administrator']},
  {id: 'daily', label: 'Day view', icon: ic(Squares2X2Icon), group: 'Care', roles: ['administrator']},
  {id: 'insurance', label: 'Insurance', icon: ic(ShieldCheckIcon), group: 'Care', roles: ['patient', 'billing_officer', 'administrator']},
  {id: 'feedback', label: 'Feedback', icon: ic(ChatBubbleLeftRightIcon), group: 'Care', roles: ['patient', 'administrator']},
  {id: 'tasks', label: 'Care tasks', icon: ic(ClipboardDocumentListIcon), group: 'Clinical', roles: ['nurse', 'doctor', 'administrator']},
  {id: 'requests', label: 'Requests', icon: ic(InboxStackIcon), group: 'Clinical', roles: ['doctor', 'nurse', 'receptionist', 'lab_technician', 'pharmacist', 'administrator']},
  {id: 'staff', label: 'Staff', icon: ic(UserPlusIcon), group: 'Operations', roles: ['administrator']},
  {id: 'observe', label: 'Grafana', icon: ic(PresentationChartLineIcon), group: 'Operations', roles: ['administrator', 'sre']},
  {id: 'billing', label: 'Billing', icon: ic(BanknotesIcon), group: 'Operations', roles: ['billing_officer', 'administrator']},
  {id: 'monitoring', label: 'Monitoring', icon: ic(ChartBarIcon), group: 'Operations', roles: ['sre', 'administrator']},
];
const allowed = (p, role) => p.roles === '*' || p.roles.includes(role);
const ROLE_LABEL = {patient: 'Patient', receptionist: 'Reception', doctor: 'Doctor', nurse: 'Nurse', lab_technician: 'Laboratory', pharmacist: 'Pharmacy', billing_officer: 'Billing', administrator: 'Administrator', sre: 'Site reliability'};

function Toasts({items, drop}) {
  return (
    <section className="toasts" aria-live="polite">
      <AnimatePresence>{items.map(t => (
        <motion.section key={t.id} className="toast" layout initial={{opacity: 0, x: 40, scale: 0.96}} animate={{opacity: 1, x: 0, scale: 1}} exit={{opacity: 0, x: 40}} transition={{duration: 0.45, ease: EASE}} onClick={() => drop(t.id)}>
          <span className="toast-dot" /><span><b>{t.head}</b><em>{t.body}</em></span>
        </motion.section>))}
      </AnimatePresence>
    </section>
  );
}

function Watcher({me, push}) {
  const names = usePatientNames(); const {rows} = useLive('/appointment/v1/appointments', 3000); const seen = useRef(null); const nm = useRef(names); nm.current = names;
  useEffect(() => {
    if (!rows) return; const ids = new Set(rows.map(r => r.id));
    if (seen.current) rows.filter(r => !seen.current.has(r.id) && (me.role !== 'doctor' || r.doctor_id === me.staff_id)).forEach(r => push({head: me.role === 'doctor' ? 'New appointment on your schedule' : 'New booking in the queue', body: `${nm.current[r.patient_id] || r.patient_id} · ${prettySlot(r.slot)} · via ${r.channel === 'agent' ? 'AI concierge' : title(r.channel)}`}));
    seen.current = ids;
  }, [rows]); // eslint-disable-line
  return null;
}

function Hero({eyebrow, heading, sub, children, stats}) {
  return (
    <Reveal>
      <section className="stage hero-dark">
        <section className="aurora-layer"><Aurora colorStops={['#0E59E2', '#22B4F2', '#0E59E2']} amplitude={0.9} blend={0.7} speed={0.5} height={0.6} /></section>
        <section className="above ink">
          <HStack hAlign="between" gap={6} padding={6} paddingBlockEnd={12}>
            <VStack gap={3} maxWidth={560} hAlign="start">
              <span className="eyebrow">{eyebrow}</span>
              <BlurText text={heading} className="h-hero" delay={90} animateBy="words" />
              <Text type="large">{sub}</Text>
              <HStack gap={2}>{children}</HStack>
            </VStack>
            {stats ? <section className="glass-dark"><Grid columns={2} gap={5}>{stats.map(([l, v, s]) => <VStack gap={0} key={l}><span className="big-num"><CountUp to={v} duration={1.6} separator="," suffix={s || ''} /></span><span className="mini">{l}</span></VStack>)}</Grid></section> : null}
          </HStack>
          <Ecg className="ecg-hero" />
        </section>
      </section>
    </Reveal>
  );
}

function BookingFeed({names, filter, limit = 6, empty}) {
  const {rows} = useLive('/appointment/v1/appointments', 3000);
  const list = (rows || []).filter(filter || (() => true)).slice().reverse().slice(0, limit);
  if (!rows) return <ProgressBar label="Loading" isIndeterminate isLabelHidden />;
  if (!list.length) return <EmptyState title="No bookings yet" description={empty || 'New bookings appear here the moment they are made.'} />;
  return (
    <ul className="feed"><AnimatePresence initial={false}>{list.map(a => (
      <motion.li key={a.id} layout initial={{opacity: 0, y: -10}} animate={{opacity: 1, y: 0}} exit={{opacity: 0}} transition={{duration: 0.4, ease: EASE}}>
        <Avatar name={names[a.patient_id] || 'P'} /><span className="grow"><b>{names[a.patient_id] || `Patient ${a.patient_id}`}</b><em>{prettySlot(a.slot)} · {title(a.department)}</em></span>
        <Badge label={a.channel === 'agent' ? 'AI concierge' : title(a.channel)} variant={a.channel === 'agent' ? 'info' : 'neutral'} /><Badge label={title(a.status)} variant={variantFor(a.status)} />
      </motion.li>))}</AnimatePresence></ul>
  );
}

function Overview({me, go}) {
  const names = usePatientNames(); const patient = me.role === 'patient'; const staff = ['receptionist', 'doctor', 'nurse', 'administrator'].includes(me.role);
  const [k, setK] = useState({});
  useEffect(() => {
    const t = async (key, p, f) => { try { const d = await api(p); setK(o => ({...o, [key]: f(d)})); } catch { /* role may not allow */ } };
    t('appts', '/appointment/v1/appointments', d => d); t('beds', '/bed_ward/v1/occupancy', d => d); t('appr', '/orchestrator/v1/approvals', d => d.length);
    t('mon', '/ui/monitoring', d => d); t('doctors', '/doctor_staff/v1/doctors', d => d.length);
  }, []);
  const mine = (k.appts || []).filter(a => me.role !== 'doctor' || a.doctor_id === me.staff_id);
  const occ = k.beds && typeof k.beds === 'object' ? Object.entries(k.beds).filter(([, v]) => typeof v === 'number' || typeof v?.ratio === 'number') : [];
  const avg = occ.length ? occ.reduce((a, [, v]) => a + (typeof v === 'number' ? v : v.ratio), 0) / occ.length : 0;
  const hr = new Date().getHours(); const hello = hr < 12 ? 'Good morning' : hr < 17 ? 'Good afternoon' : 'Good evening';
  return (
    <VStack gap={5}>
      <Hero eyebrow={`${ROLE_LABEL[me.role]} workspace`} heading={`${hello}, ${me.name.split(' ')[0]}`} sub={patient ? 'Book a visit by simply asking. Your care team is kept in the loop automatically.' : 'Every department in one calm view. Agents prepare the work, people make the call.'}
        stats={patient ? null : [['Bookings today', mine.length], ['Doctors on roster', k.doctors ?? 0], ['Awaiting approval', k.appr ?? 0], ['Alerts firing', k.mon?.alerts.length ?? 0]]}>
        {patient ? <Button label="Book with the concierge" variant="primary" onClick={() => go('assistant')} /> : null}
        {me.role === 'receptionist' || me.role === 'administrator' ? <Button label="Open front desk" variant="primary" onClick={() => go('frontdesk')} /> : null}
        {me.role === 'doctor' ? <Button label="View my schedule" variant="primary" onClick={() => go('schedule')} /> : null}
      </Hero>
      {patient ? <MyToken /> : null}
      {staff ? <Reveal delay={0.1}><Grid columns={{minWidth: 280}} gap={3}>
        <Gauge label="Bed occupancy" value={Math.round(avg * 100)} suffix="%" hint="average across wards" />
        <Gauge label="Pending approvals" value={k.appr ?? 0} max={10} hint="awaiting human sign-off" />
        <Gauge label="Appointments" value={mine.length} max={Math.max(10, mine.length)} hint={me.role === 'doctor' ? 'on your schedule' : 'across all doctors'} />
      </Grid></Reveal> : null}
      <Reveal delay={0.2}>
        <Grid columns={{minWidth: 400}} gap={3}>
          <Panel title={patient ? 'Your appointments' : 'Live booking feed'} desc={patient ? 'Everything you have booked' : 'Updates every few seconds, including bookings made by the AI concierge'}>
            <BookingFeed names={names} filter={a => me.role !== 'doctor' || a.doctor_id === me.staff_id} empty={patient ? 'Ask the concierge to book your first visit.' : undefined} />
          </Panel>
          {k.mon ? <Panel title="Platform health" desc="Requests per service this run" actions={<HStack gap={2}><StatusDot variant={k.mon.alerts.length ? 'error' : 'success'} isPulsing label="status" /><Text type="supporting" size="xsm">{k.mon.alerts.length ? `${k.mon.alerts.length} alert(s)` : 'All systems healthy'}</Text></HStack>}><Data data={k.mon.services} /></Panel>
            : <Panel title="How your care team stays in the loop" desc="Powered by events between services"><ul className="loop big"><li><span className="tick done"/> <span><b>You book</b><em>Concierge agent reserves the slot</em></span></li><li><span className="tick done"/> <span><b>Reception and doctor are notified</b><em>Their schedules update automatically</em></span></li><li><span className="tick done"/> <span><b>You get confirmation and reminders</b><em>24 hours and 2 hours before</em></span></li></ul></Panel>}
        </Grid>
      </Reveal>
    </VStack>
  );
}

function ApptTable({rows, names, me, reload, actions}) {
  const [busy, setBusy] = useState('');
  const act = async (id, what) => { setBusy(id + what); try { if (what === 'checkin') { const r = await api('/ui/checkin', {method: 'POST', body: {appointment_id: id}}); toast('Patient checked in', r.token ? `Queue token ${r.token.number} issued. The doctor and nurses can see it.` : ''); } else { await api(`/appointment/v1/appointments/${id}/${what}`, {method: 'POST', body: {}}); toast('Appointment updated'); } await reload(); } catch (e) { toast('That did not work', e.message); } setBusy(''); };
  if (!rows) return <ProgressBar label="Loading" isIndeterminate isLabelHidden />;
  if (!rows.length) return <EmptyState title="No appointments yet" description="They will appear here as soon as they are booked." />;
  const cols = [
    {key: 'patient_id', header: 'Patient', renderCell: r => <HStack gap={2}><Avatar name={names[r.patient_id] || r.patient_id} /><VStack gap={0} hAlign="start"><Text weight="medium">{names[r.patient_id] || r.patient_id}</Text><Text type="supporting" size="xsm">{r.patient_id}</Text></VStack></HStack>},
    {key: 'slot', header: 'When', renderCell: r => <Text>{prettySlot(r.slot)}</Text>},
    {key: 'department', header: 'Department', renderCell: r => <Text>{title(r.department)}</Text>},
    {key: 'channel', header: 'Booked via', renderCell: r => <Badge label={r.channel === 'agent' ? 'AI concierge' : title(r.channel)} variant={r.channel === 'agent' ? 'info' : 'neutral'} />},
    {key: 'status', header: 'Status', renderCell: r => <Badge label={title(r.status)} variant={variantFor(r.status)} />},
  ];
  if (actions) cols.push({key: 'a', header: '', width: 240, renderCell: r => r.status === 'booked' ? <HStack gap={1}><Button label="Check in" size="sm" variant="primary" isLoading={busy === r.id + 'checkin'} onClick={() => act(r.id, 'checkin')} /><Button label="No-show" size="sm" variant="ghost" isLoading={busy === r.id + 'noshow'} onClick={() => act(r.id, 'noshow')} /></HStack> : <Text type="supporting" size="xsm">-</Text>});
  return <Table data={rows} columns={cols} idKey="id" hasHover />;
}

function FrontDesk({me}) {
  const names = usePatientNames(); const {rows, reload} = useLive('/appointment/v1/appointments', 3000);
  const r = rows || []; const agent = r.filter(a => a.channel === 'agent').length;
  return (
    <VStack gap={4}>
      <PageHeader eyebrow="Reception" title="Front desk" desc="Every booking lands here the moment it is made, whether the patient used the AI concierge or called the desk." />
      <Reveal><Grid columns={{minWidth: 200}} gap={3}><Stat label="Active bookings" value={r.filter(a => a.status === 'booked').length} hint="waiting to be seen" /><Stat label="Booked by AI concierge" value={agent} hint="no desk time needed" /><Stat label="Checked in" value={r.filter(a => a.status === 'checked_in').length} hint="in the waiting area" /><Stat label="No-shows" value={r.filter(a => a.status === 'no_show').length} /></Grid></Reveal>
      <Panel title="Today's queue" desc="Refreshes automatically. Check patients in as they arrive."><ApptTable rows={rows} names={names} me={me} reload={reload} actions /></Panel>
    </VStack>
  );
}

function Schedule({me}) {
  const names = usePatientNames(); const {rows, reload} = useLive('/appointment/v1/appointments', 3000);
  const mine = rows ? rows.filter(a => a.doctor_id === me.staff_id).sort((a, b) => a.slot.localeCompare(b.slot)) : null;
  return (
    <VStack gap={4}>
      <PageHeader eyebrow="Doctor" title="My schedule" desc="New appointments appear on their own. Reception is already aware of each one." />
      <Reveal><Grid columns={{minWidth: 200}} gap={3}><Stat label="On your schedule" value={mine?.filter(a => a.status === 'booked').length || 0} /><Stat label="Checked in" value={mine?.filter(a => a.status === 'checked_in').length || 0} hint="ready to be seen" /><Stat label="Booked by AI concierge" value={mine?.filter(a => a.channel === 'agent').length || 0} /></Grid></Reveal>
      <Panel title="Upcoming appointments"><ApptTable rows={mine} names={names} me={me} reload={reload} /></Panel>
    </VStack>
  );
}

function Appointments({me}) {
  const names = usePatientNames(); const {rows, reload} = useLive('/appointment/v1/appointments', 4000);
  return (<VStack gap={4}><PageHeader eyebrow="Care" title="Appointments" desc={me.role === 'patient' ? 'Your upcoming and past visits.' : 'All appointments across departments.'} /><Panel title="All appointments"><ApptTable rows={rows} names={names} me={me} reload={reload} actions={me.role === 'receptionist'} /></Panel></VStack>);
}

function Approvals() {
  const [n, setN] = useState(0); const [err, setErr] = useState('');
  const decide = async (id, approve) => { try { await api(`/orchestrator/v1/approvals/${id}/decision`, {method: 'POST', body: {approve, reason: approve ? 'approved in console' : 'rejected in console'}}); setN(x => x + 1); setErr(''); } catch (e) { setErr(e.message); } };
  return (
    <VStack gap={4}>
      <PageHeader eyebrow="Clinical" title="Approvals" desc="AI agents draft and propose. A clinician or officer decides. Every decision is audited." />
      {err ? <Banner status="error" title="Could not record decision" description={err} collapsible={false} /> : null}
      <Load key={n} path="/orchestrator/v1/approvals" title="Waiting for your sign-off" desc="Expires after 30 minutes, then escalates">
        {d => (d.length ? <VStack gap={2}>{d.map(a => (<Card key={a.id} padding={4} variant="muted"><HStack hAlign="between"><VStack gap={1} hAlign="start"><HStack gap={2}><Badge label={title(a.agent || 'agent')} variant="info" /><Badge label={title(a.status || 'pending')} variant="warning" /></HStack><Text>{a.summary || a.title || a.action || 'Agent action awaiting approval'}</Text><Text type="supporting" size="xsm">Needs role: {title(a.role)}</Text></VStack><HStack gap={2}><Button label="Reject" variant="ghost" onClick={() => decide(a.id, false)} /><Button label="Approve" variant="primary" onClick={() => decide(a.id, true)} /></HStack></HStack></Card>))}</VStack> : <EmptyState title="Queue is clear" description="No agent action is waiting for sign-off." />)}
      </Load>
    </VStack>
  );
}

function Monitoring() {
  return (
    <VStack gap={4}><PageHeader eyebrow="Operations" title="Monitoring" desc="Health of every service, alerts from the platform runbook and agent activity." />
      <Load path="/ui/monitoring" title="Platform status">
        {d => (<VStack gap={4}>
          {d.alerts.length ? d.alerts.map((a, i) => <Banner key={i} status="error" title={`${a.alert} (${a.severity})`} description={a.detail} collapsible={false} />) : <Banner status="success" title="No alerts firing" description="All alert rules are quiet." collapsible={false} />}
          <Grid columns={{minWidth: 200}} gap={3}><Stat label="Events published" value={d.events.published} /><Stat label="Dead-lettered" value={d.events.dead_lettered} /><Stat label="Appointments booked" value={d.booked} /></Grid>
          <Heading level={4}>Requests per service</Heading><Data data={d.services} /><Heading level={4}>Agent runs</Heading><Data data={d.agent_runs} />
        </VStack>)}
      </Load></VStack>
  );
}

function Raw() { const [t, setT] = useState('Loading...'); useEffect(() => { rawText('/ui/prom_view').then(setT, e => setT(e.message)); }, []); return <pre className="raw-metrics">{t}</pre>; }
const GRAFANA = 'http://localhost:3001', PROM = 'http://localhost:9091';
function Observe() {
  const [view, setView] = useState('grafana');
  const src = {grafana: `${GRAFANA}/d/citycare/citycare-smart-hospital?orgId=1&kiosk&theme=light&refresh=5s`, prometheus: `${PROM}/targets`, raw: '/ui/prom'}[view];
  return (
    <VStack gap={3}>
      <PageHeader eyebrow="Observability" title="Metrics" desc="Live platform metrics scraped by Prometheus every 5 seconds and drawn in Grafana: traffic, latency, model health, agents and events." />
      <HStack gap={3} vAlign="center"><SegmentedControl label="Source" value={view} onChange={setView}><SegmentedControlItem value="grafana" label="Grafana dashboard" /><SegmentedControlItem value="prometheus" label="Prometheus targets" /><SegmentedControlItem value="raw" label="Raw metrics" /></SegmentedControl>
        <a className="ext" href={view === 'grafana' ? GRAFANA : view === 'prometheus' ? PROM : '/ui/prom_view'} target="_blank" rel="noreferrer">Open in a new tab</a></HStack>
      {view === 'raw' ? <Raw /> : <iframe className="obs-frame" title="Observability" src={src} />}
      <Text type="supporting" size="xsm">Start the stack with: docker compose -f frontend/observability/docker-compose.yml up -d. If the frame is blank, the containers are not running.</Text>
    </VStack>
  );
}

const DEPT_OPTS = [['dermatology', 'Dermatology'], ['general_medicine', 'General medicine'], ['cardiology', 'Cardiology'], ['pediatrics', 'Paediatrics']];

function Staff() {
  const [f, setF] = useState({role: 'doctor', name: '', department: 'dermatology', username: '', password: ''}); const [fe, setFe] = useState({}); const [err, setErr] = useState(''); const [ok, setOk] = useState(null); const [busy, setBusy] = useState(false); const [n, setN] = useState(0);
  const {rows} = useLive(`/ui/admin/staff?${n}`, 6000);
  const set = k => v => { setF(o => ({...o, [k]: v})); setFe(o => ({...o, [k]: undefined})); setOk(null); };
  const st = k => (fe[k] ? {type: 'error', message: fe[k]} : undefined);
  const suggest = () => { const base = f.name.toLowerCase().replace(/^dr\.?\s+/, '').replace(/[^a-z]+/g, '.').replace(/^\.+|\.+$/g, ''); return f.role === 'doctor' ? `dr.${base}` : base; };
  const create = async () => {
    const e = {}; const uname = (f.username || suggest()).trim().toLowerCase();
    if (f.name.trim().length < 3) e.name = 'Please enter the full name (at least 3 characters).'; else if (!/^[A-Za-z][A-Za-z .'-]+$/.test(f.name.trim())) e.name = 'Names can only contain letters, spaces, dots, hyphens and apostrophes.';
    if (!/^[a-z0-9._-]{3,30}$/.test(uname)) e.username = 'Use 3 to 30 lowercase letters, numbers, dots, hyphens or underscores, with no spaces.';
    if (f.password.length < 8) e.password = 'The password needs at least 8 characters.';
  if (!/[A-Za-z]/.test(f.password) || !/\d/.test(f.password)) e.password = e.password || 'Use at least one letter and one number so the password is harder to guess.';
    if (f.role === 'doctor' && !f.department) e.department = 'Please choose a department.';
    setFe(e); setErr(''); setOk(null); if (Object.keys(e).length) { setErr('Please correct the details marked below and try again.'); return; }
    setBusy(true);
    try { const r = await api('/ui/admin/staff', {method: 'POST', body: {role: f.role, name: f.name.trim(), department: f.role === 'doctor' ? f.department : null, username: uname, password: f.password}}); setOk({...r, password: f.password}); setF(o => ({...o, name: '', username: '', password: ''})); setN(x => x + 1); }
    catch (x) { if (/taken/i.test(x.message)) setFe({username: x.message}); setErr(x.message); }
    setBusy(false);
  };
  const doctors = (rows || []).filter(r => r.role === 'doctor'); const recep = (rows || []).filter(r => r.role === 'receptionist');
  return (
    <VStack gap={4}>
      <PageHeader eyebrow="Administration" title="Staff" desc="Add doctors and receptionists. A new doctor joins the booking roster immediately, so patients and the AI concierge can book them." />
      <Reveal><Grid columns={{minWidth: 200}} gap={3}><Stat label="Doctors" value={doctors.length} hint="on the roster" /><Stat label="Receptionists" value={recep.length} hint="front desk accounts" /></Grid></Reveal>
      <Reveal delay={0.1}><Grid columns={{minWidth: 420}} gap={3}>
        <Panel title="Add a staff member" desc="Share the username and password with them securely. They can sign in straight away.">
          <VStack gap={3}>
            <SegmentedControl label="Role" value={f.role} onChange={set('role')} layout="fill"><SegmentedControlItem value="doctor" label="Doctor" /><SegmentedControlItem value="receptionist" label="Receptionist" /></SegmentedControl>
            <TextInput label="Full name" value={f.name} onChange={set('name')} placeholder={f.role === 'doctor' ? 'e.g. Neha Kulkarni' : 'e.g. Priya Nair'} isRequired status={st('name')} statusVariant="detached" />
            {f.role === 'doctor' ? <Selector label="Department" options={DEPT_OPTS.map(([v, l]) => ({value: v, label: l}))} value={f.department} onChange={set('department')} /> : null}
            <Grid columns={2} gap={3}><TextInput label="Username" value={f.username} onChange={set('username')} placeholder={f.name ? suggest() : 'e.g. dr.neha.kulkarni'} status={st('username')} statusVariant="detached" /><TextInput label="Password" type="password" value={f.password} onChange={set('password')} onEnter={create} isRequired status={st('password')} statusVariant="detached" /></Grid>
            {err ? <Banner status="error" title="Could not add staff member" description={err} collapsible={false} /> : null}
            {ok ? <Banner status="success" title={`${ok.name} was added`} description={`They can now sign in as ${ok.username}${ok.role === 'doctor' ? ` and appear on the booking roster (${title(ok.department)})` : ' and use the front desk'}.`} collapsible={false} /> : null}
            <Button label={f.role === 'doctor' ? 'Add doctor' : 'Add receptionist'} variant="primary" size="lg" isLoading={busy} onClick={create} />
          </VStack>
        </Panel>
        <Panel title="Current staff" desc="Doctors and reception accounts that can sign in">
          {rows ? <Table data={rows} columns={[{key: 'name', header: 'Name', renderCell: r => <HStack gap={2}><Avatar name={r.name} tone={r.role === 'doctor' ? 'teal' : 'blue'} /><VStack gap={0} hAlign="start"><Text weight="medium">{r.name}</Text><Text type="supporting" size="xsm">{r.username}</Text></VStack></HStack>}, {key: 'role', header: 'Role', renderCell: r => <Badge label={title(r.role)} variant={r.role === 'doctor' ? 'info' : 'neutral'} />}, {key: 'department', header: 'Department', renderCell: r => <Text>{r.department ? title(r.department) : 'Front desk'}</Text>}]} idKey="username" density="compact" hasHover /> : <ProgressBar label="Loading" isIndeterminate isLabelHidden />}
        </Panel>
      </Grid></Reveal>
    </VStack>
  );
}

const SIMPLE = {
  patients: ['Care', 'Patients', 'Registered patients in the hospital registry. Details are limited by your role.', [['Patient registry', '/patient/v1/patients']]],
  beds: ['Clinical', 'Beds and wards', 'Live occupancy by ward and the status of every bed.', [['Ward occupancy', '/bed_ward/v1/occupancy'], ['Beds', '/bed_ward/v1/beds']]],
  labs: ['Clinical', 'Laboratory', 'Orders, results and critical-value alerts.', [['Lab orders', '/lab/v1/lab/orders'], ['Critical values', '/lab/v1/lab/critical']]],
  pharmacy: ['Clinical', 'Pharmacy', 'Prescriptions awaiting dispensing and current stock.', [['Dispensing queue', '/pharmacy/v1/pharmacy/queue'], ['Stock', '/pharmacy/v1/stock']]],
  billing: ['Operations', 'Billing', 'Charges collected from care events, ready for invoicing.', [['Charges', '/billing/v1/charges']]],
};

export default function App() {
  const qs = new URLSearchParams(window.location.search);
  const [view, setView] = useState(qs.get('view') || 'home'); const [me, setMe] = useState(null); const [page, setPage] = useState(qs.get('page') || 'overview'); const [toasts, setToasts] = useState([]); const [notice, setNotice] = useState('');
  const push = t => { const id = Math.random().toString(36).slice(2); setToasts(o => [...o.slice(-3), {...t, id}]); setTimeout(() => setToasts(o => o.filter(x => x.id !== id)), 8000); };
  const done = u => { setMe(u); setPage(qs.get('page') || (u.role === 'patient' ? 'assistant' : 'overview')); setView('app'); };
  useEffect(() => { const u = qs.get('as'); if (u) import('./Auth.jsx').then(m => m.signIn(u, 'Passw0rd!').then(done)); }, []); // eslint-disable-line
  const [cmd, setCmd] = useState(qs.get('cmd') === '1');
  useEffect(() => {
    const t = e => push(e.detail); const x = () => { setToken(''); setMe(null); setView('login'); setPage('overview'); setNotice('Your session ended for your safety. Please sign in again.'); };
    const k = e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setCmd(o => !o); } };
    window.addEventListener('citycare-toast', t); window.addEventListener('citycare-expired', x); window.addEventListener('keydown', k);
    return () => { window.removeEventListener('citycare-toast', t); window.removeEventListener('citycare-expired', x); window.removeEventListener('keydown', k); };
  }, []); // eslint-disable-line
  const out = () => { setToken(''); setMe(null); setView('home'); setPage('overview'); };
  if (view === 'home') return <Home onSignIn={() => setView('login')} onRegister={() => setView('register')} />;
  if (view === 'login' && !me) return <Login onDone={done} onBack={() => setView('home')} onRegister={() => setView('register')} notice={notice} />;
  if (view === 'register' && !me) return <Register onDone={u => { setNotice(''); done(u); }} onBack={() => setView('home')} onLogin={() => setView('login')} />;
  if (!me) return null;
  const pages = PAGES.filter(p => allowed(p, me.role)); const cur = pages.find(p => p.id === page) || pages[0]; const groups = ['Care', 'Clinical', 'Operations'];
  const EXTRA = {queue: () => <Queue me={me} />, daily: () => <DayView />, insurance: () => <Insurance me={me} />, feedback: () => <Feedback me={me} />, tasks: () => <CareTasks me={me} />, requests: () => <Requests me={me} />};
  const core = EXTRA[cur.id] ? EXTRA[cur.id]() : null;
  const body0 = core ? null : cur.id === 'overview' ? <Overview me={me} go={setPage} /> : cur.id === 'staffai' ? <VStack gap={4}><PageHeader eyebrow="AI assistant" title="Ask the hospital" desc="Schedules, patients, medicines and lab orders, answered from live records." /><StaffAssistant me={me} /></VStack> : cur.id === 'assistant' ? <VStack gap={4}><PageHeader eyebrow="AI concierge" title="Book in one sentence" desc="Describe what you need. The concierge finds a time, you confirm, and the care team is informed automatically." /><Concierge name={me.name} /></VStack>
    : cur.id === 'frontdesk' ? <FrontDesk me={me} /> : cur.id === 'schedule' ? <Schedule me={me} /> : cur.id === 'appointments' ? <Appointments me={me} /> : cur.id === 'approvals' ? <Approvals /> : cur.id === 'monitoring' ? <Monitoring /> : cur.id === 'staff' ? <Staff /> : cur.id === 'observe' ? <Observe />
    : <VStack gap={4}><PageHeader eyebrow={SIMPLE[cur.id][0]} title={SIMPLE[cur.id][1]} desc={SIMPLE[cur.id][2]} />{SIMPLE[cur.id][3].map(([t, p]) => <Load key={p} path={p} title={t} />)}</VStack>;
  const body = core || (['assistant', 'staffai'].includes(cur.id) ? <VStack gap={4}>{body0}<MemoryChip /></VStack> : body0);
  return (
    <AppShell
      topNav={<TopNav heading={<HStack gap={2}><HeartIcon width={24} height={24} /><Heading level={4}>CityCare</Heading></HStack>} endContent={<HStack gap={3}><button type="button" className="cmd-btn" onClick={() => setCmd(true)} aria-label="Search pages"><MagnifyingGlassIcon width={16} height={16} /><span>Search</span><kbd>Ctrl K</kbd></button><Badge label={ROLE_LABEL[me.role]} variant="info" /><HStack gap={2}><Avatar name={me.name} /><Text weight="medium">{me.name}</Text></HStack><Button label="Sign out" size="sm" variant="ghost" icon={<ArrowRightOnRectangleIcon width={16} height={16} />} onClick={out} /></HStack>} />}
      sideNav={<SideNav>{groups.map(g => { const items = pages.filter(p => p.group === g); return items.length ? <SideNavSection key={g} title={g}>{items.map(p => <SideNavItem key={p.id} label={p.label} icon={p.icon} isSelected={cur.id === p.id} onClick={() => setPage(p.id)} />)}</SideNavSection> : null; })}</SideNav>}
    >
      <Layout><LayoutContent padding={5}>
        <AnimatePresence mode="wait"><motion.section className="blk" key={cur.id} initial={{opacity: 0, y: 12}} animate={{opacity: 1, y: 0}} exit={{opacity: 0, y: -6}} transition={{duration: 0.3, ease: EASE}}>{body}</motion.section></AnimatePresence>
      </LayoutContent></Layout>
      {['receptionist', 'doctor', 'administrator'].includes(me.role) ? <Watcher me={me} push={push} /> : null}
      <AnimatePresence>{cmd ? <CommandPalette pages={pages} onGo={setPage} onClose={() => setCmd(false)} /> : null}</AnimatePresence>
      <Toasts items={toasts} drop={id => setToasts(o => o.filter(x => x.id !== id))} />
    </AppShell>
  );
}
