import React, {useEffect, useState, useCallback, useRef} from 'react';
import {motion} from 'motion/react';
import {VStack, HStack} from '@astryxdesign/core/Layout';
import {Card} from '@astryxdesign/core/Card';
import {Text, Heading} from '@astryxdesign/core/Text';
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {Table} from '@astryxdesign/core/Table';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Banner} from '@astryxdesign/core/Banner';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import CountUp from './rb/CountUp.jsx';

export const EASE = [0.22, 1, 0.36, 1];
let TOKEN = '';
export const setToken = t => { TOKEN = t; };
export const toast = (head, body = '') => window.dispatchEvent(new CustomEvent('citycare-toast', {detail: {head, body}}));
export function Skeleton({h = 14, w = '100%', r = 8}) { return <span className="skel" style={{height: h, width: w, borderRadius: r}} />; }
export function SkeletonRows({n = 4}) { return <span className="skel-rows">{Array.from({length: n}, (_, i) => <span key={i} className="skel-row"><Skeleton h={32} w={32} r={16} /><span className="grow"><Skeleton h={12} w={`${55 + (i * 13) % 35}%`} /><Skeleton h={10} w="30%" /></span><Skeleton h={22} w={70} r={11} /></span>)}</span>; }
export async function api(path, opts = {}) {
  const r = await fetch(path, {method: opts.method || 'GET', headers: {'Content-Type': 'application/json', ...(TOKEN ? {Authorization: `Bearer ${TOKEN}`} : {})}, body: opts.body ? JSON.stringify(opts.body) : undefined});
  const j = await r.json().catch(() => ({}));
  if (r.status === 401 && TOKEN) { TOKEN = ''; window.dispatchEvent(new CustomEvent('citycare-expired')); }  // session ended: back to sign-in
  if (!r.ok && Array.isArray(j?.detail)) throw new Error(j.detail.map(d => `${({dob: 'Date of birth', phone: 'Mobile number', name: 'Full name', username: 'Username', password: 'Password', email: 'Email'})[d.loc?.slice(-1)[0]] || d.loc?.slice(-1)[0]}: ${String(d.msg).replace(/^Value error, /, '')}`).join('. '));
  if (!r.ok) throw new Error(j?.error?.message || j?.detail?.message || (typeof j?.detail === 'string' ? j.detail : null) || j?.message || `Request failed (${r.status})`);
  return j;
}
export const rawText = async path => { const r = await fetch(path, {headers: TOKEN ? {Authorization: `Bearer ${TOKEN}`} : {}}); if (!r.ok) throw new Error(`Not available (${r.status})`); return r.text(); };
export const fmt = v => (v === null || v === undefined ? '' : typeof v === 'object' ? JSON.stringify(v).slice(0, 60) : String(v));
export const variantFor = v => (/(ok|booked|ready|released|paid|active|dispensed|approved|available|checked|delivered|free)/i.test(v) ? 'success' : /(critical|fail|denied|cancel|rejected|no_show|dead|expired)/i.test(v) ? 'error' : /(pending|wait|open|late|low|draft|scheduled)/i.test(v) ? 'warning' : 'neutral');
export const initials = n => String(n || '?').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase();
export const prettySlot = s => { const d = new Date(s); return Number.isNaN(+d) ? s : `${d.toLocaleDateString(undefined, {weekday: 'short', day: 'numeric', month: 'short'})} · ${d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})}`; };
export const title = s => String(s || '').replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase());

export function Avatar({name, tone = 'blue'}) { return <span className={`avatar ${tone}`}>{initials(name)}</span>; }

export function Reveal({children, delay = 0}) {
  return <motion.section className="blk" initial={{opacity: 0, y: 16}} animate={{opacity: 1, y: 0}} transition={{duration: 0.6, delay, ease: EASE}}>{children}</motion.section>;
}
export function Ecg({className = ''}) {
  return (<svg className={`ecg ${className}`} viewBox="0 0 1200 120" preserveAspectRatio="none" aria-hidden="true"><path d="M0 60 H300 L330 60 L350 20 L378 104 L402 8 L424 60 H640 L664 60 L682 34 L702 84 L722 60 H1200" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>);
}
export function Typing() { return <span className="typing" aria-label="Assistant is typing"><i /><i /><i /></span>; }

export function PageHeader({eyebrow, title: t, desc, actions}) {
  return (
    <motion.section className="blk page-head" initial={{opacity: 0, y: 10}} animate={{opacity: 1, y: 0}} transition={{duration: 0.5, ease: EASE}}>
      <HStack hAlign="between" gap={4}>
        <VStack gap={1} hAlign="start">{eyebrow ? <span className="kicker">{eyebrow}</span> : null}<Heading level={2}>{t}</Heading>{desc ? <Text type="supporting">{desc}</Text> : null}</VStack>
        {actions ? <HStack gap={2}>{actions}</HStack> : null}
      </HStack>
    </motion.section>
  );
}

export function Stat({label, value, hint, suffix = ''}) {
  return (
    <section className="lift blk"><Card padding={5}><VStack gap={1}>
      <Text type="supporting" size="xsm">{label}</Text>
      <span className="stat-num"><CountUp to={Number(value) || 0} duration={1.2} suffix={suffix} /></span>
      {hint ? <Text type="supporting" size="xsm">{hint}</Text> : null}
    </VStack></Card></section>
  );
}

export function Gauge({label, value, max = 100, suffix = '', hint}) {
  const pct = Math.max(0, Math.min(1, max ? value / max : 0)); const r = 44; const c = 2 * Math.PI * r;
  const [on, setOn] = useState(false); useEffect(() => { const t = setTimeout(() => setOn(true), 350); return () => clearTimeout(t); }, []);
  return (
    <section className="lift blk"><Card padding={5}><HStack gap={4}>
      <svg width="96" height="96" viewBox="0 0 110 110" role="img" aria-label={`${label} ${value}${suffix}`}>
        <circle cx="55" cy="55" r={r} fill="none" stroke="currentColor" strokeOpacity=".1" strokeWidth="8" />
        <circle cx="55" cy="55" r={r} fill="none" stroke="#0E59E2" strokeWidth="8" strokeLinecap="round" strokeDasharray={`${on ? pct * c : 0} ${c}`} transform="rotate(-90 55 55)" style={{transition: 'stroke-dasharray 1.4s cubic-bezier(.22,1,.36,1)'}} />
      </svg>
      <VStack gap={1}><Text type="supporting" size="xsm">{label}</Text><Heading level={2}><CountUp to={value} duration={1.4} suffix={suffix} /></Heading><Text type="supporting" size="xsm">{hint}</Text></VStack>
    </HStack></Card></section>
  );
}

// patient id -> name lookup for roles that may search patients
export function usePatientNames() {
  const [m, setM] = useState({});
  useEffect(() => { api('/ui/names').then(setM).catch(() => {}); }, []);
  return m;
}

export function useLive(path, ms = 3000) {
  const [rows, setRows] = useState(null); const [err, setErr] = useState('');
  const tick = useCallback(() => api(path).then(d => { setRows(d); setErr(''); }, e => setErr(e.message)), [path]);
  useEffect(() => { tick(); const t = setInterval(tick, ms); return () => clearInterval(t); }, [tick, ms]);
  return {rows, err, reload: tick};
}

export function Data({data, names = {}}) {
  const rows = Array.isArray(data) ? data : data && typeof data === 'object' ? Object.entries(data).map(([k, v]) => ({field: k, value: v})) : [];
  if (!rows.length) return <EmptyState title="Nothing here yet" description="No records for your role in this run." />;
  const keys = Object.keys(rows[0]).filter(k => rows[0][k] === null || typeof rows[0][k] !== 'object').slice(0, 6);
  const columns = keys.map(k => ({key: k, header: title(k), renderCell: r => {
    const v = fmt(r[k]);
    if (/status|state|severity|outcome/.test(k) && v) return <Badge label={title(v)} variant={variantFor(v)} />;
    if (k === 'patient_id') return <HStack gap={2}><Avatar name={names[v] || v} /><Text>{names[v] || v}</Text></HStack>;
    if (/^name$|doctor$/.test(k) && v) return <HStack gap={2}><Avatar name={v} tone="teal" /><Text weight="medium">{v}</Text></HStack>;
    if (/slot|created|time|due/.test(k) && v.length > 9) return <Text>{prettySlot(v)}</Text>;
    if (/department|channel/.test(k)) return <Text>{title(v)}</Text>;
    return <Text>{v}</Text>;
  }}));
  return <Table data={rows.slice(0, 60).map((r, i) => ({...r, _i: i}))} columns={columns} idKey="_i" density="balanced" hasHover />;
}

export function Panel({title: t, desc, actions, children}) {
  return (
    <section className="lift blk"><Card padding={5}><VStack gap={4}>
      <HStack hAlign="between"><VStack gap={0} hAlign="start"><Heading level={3}>{t}</Heading>{desc ? <Text type="supporting" size="xsm">{desc}</Text> : null}</VStack>{actions}</HStack>
      {children}
    </VStack></Card></section>
  );
}

export function Load({path, title: t, desc, children}) {
  const [s, setS] = useState({loading: true});
  const go = useCallback(() => { setS(o => ({...o, loading: !o.data})); api(path).then(d => setS({data: d}), e => setS({error: e.message})); }, [path]);
  useEffect(go, [go]);
  return (
    <Panel title={t} desc={desc} actions={<Button label="Refresh" size="sm" variant="ghost" onClick={go} />}>
      {s.loading ? <SkeletonRows n={3} /> : s.error ? <Banner status="warning" title="Not available for your role" description={s.error} collapsible={false} /> : children ? children(s.data) : <Data data={s.data} />}
    </Panel>
  );
}
