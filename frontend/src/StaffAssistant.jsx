import React, {useEffect, useRef, useState} from 'react';
import {motion, AnimatePresence} from 'motion/react';
import {PaperAirplaneIcon, SparklesIcon} from '@heroicons/react/24/solid';
import {Badge} from '@astryxdesign/core/Badge';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {api, EASE, Typing, title} from './ui.jsx';

const SUGGEST = {
  doctor: ["What's my schedule today?", 'Who am I seeing tomorrow?', 'What medicines are in the formulary for pain?', 'Can warfarin be given with aspirin?'],
  receptionist: ["What's on the schedule today?", "Show Dr. Asha Rao's appointments tomorrow", 'Free general medicine slots tomorrow', 'Find patient Ananya'],
  administrator: ['How many appointments are booked?', "What's on the schedule today?", 'Which medicines are low on stock?', 'What are the visiting hours?'],
};

function Result({tool, data}) {
  if (!data || data.error) return null;
  if (tool === 'my_schedule') return data.appointments.length ? (
    <table className="mini-table"><thead><tr><th>Time</th><th>Patient</th><th>Doctor</th><th>Status</th></tr></thead><tbody>
      {data.appointments.map((a, i) => <tr key={i}><td>{a.time}</td><td>{a.patient}</td><td>{a.doctor}</td><td><Badge label={title(a.status)} variant={a.status === 'booked' ? 'success' : 'neutral'} /></td></tr>)}
    </tbody></table>) : null;
  if (tool === 'find_patient') return data.matches.length ? (
    <ul className="facts">{data.matches.map(m => <li key={m.id}><b>{m.patient}</b><em>{m.appointments.length ? m.appointments.map(a => `${a.date} ${a.time} · ${a.doctor}`).join('  |  ') : 'No upcoming appointments'}</em></li>)}</ul>) : null;
  if (tool === 'medicine_info') return (data.formulary_matches?.length || data.reference?.length) ? (
    <section>{data.formulary_matches?.length ? <ul className="facts">{data.formulary_matches.map(d => <li key={d.name}><b>{d.name}</b><em>{title(d.class)} · {d.low_stock ? 'low stock' : 'in stock'} ({d.in_stock})</em></li>)}</ul> : null}
      {data.reference?.map((r, i) => <p key={i} className="cite"><b>{r.source}</b> {r.text}</p>)}</section>) : null;
  if (tool === 'interaction_check') return data.issues?.length ? <ul className="facts warn">{data.issues.map((x, i) => <li key={i}><b>{x.type === 'allergy' ? `Allergy conflict (${x.class})` : 'Interaction'}</b><em>{x.reference || `${x.drug} should not be given`}</em></li>)}</ul> : null;
  if (tool === 'hospital_info') return data.reference?.length ? <section>{data.reference.map((r, i) => <p key={i} className="cite"><b>{r.source}</b> {r.text}</p>)}</section> : null;
  if (tool === 'free_slots') return data.slots?.length ? <ul className="facts">{data.slots.map((s, i) => <li key={i}><b>{s.doctor}</b><em>{data.date} at {s.time}</em></li>)}</ul> : null;
  if (tool === 'lab_orders') return data.orders?.length ? <ul className="facts">{data.orders.map((o, i) => <li key={i}><b>{o.patient}</b><em>{[].concat(o.tests || []).join(', ')} · {o.status}</em></li>)}</ul> : null;
  return null;
}

export default function StaffAssistant({me}) {
  const first = (me.name || '').replace(/^Dr\.?\s*/i, '').split(' ')[0] || 'there';
  const kind = me.role === 'doctor' ? 'doctor' : me.role === 'receptionist' ? 'receptionist' : 'administrator';
  const [msgs, setMsgs] = useState([{who: 'ai', text: `Hello ${me.role === 'doctor' ? 'Dr. ' : ''}${first}. Ask me about ${me.role === 'doctor' ? 'your schedule, patients, medicines, interactions and lab orders' : me.role === 'receptionist' ? 'the day\'s schedule, patients and free slots' : 'schedules, stock and hospital figures'}. I only use the records your own sign-in can see.`}]);
  const [text, setText] = useState(''); const [busy, setBusy] = useState(false); const [last, setLast] = useState(null); const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({behavior: 'smooth', block: 'end'}); }, [msgs, busy]);
  const send = async message => {
    setBusy(true); setMsgs(m => [...m, {who: 'me', text: message}]);
    try { const j = await api('/ui/staff/chat', {method: 'POST', body: {message}}); setLast(j); setMsgs(m => [...m, {who: 'ai', text: j.reply, tool: j.tool, data: j.data, label: j.label}]); }
    catch (e) { setMsgs(m => [...m, {who: 'ai', text: `I couldn't complete that: ${e.message}`}]); }
    setBusy(false);
  };
  const auto = useRef(false);
  useEffect(() => { const q = new URLSearchParams(window.location.search).get('q'); if (q && !auto.current) { auto.current = true; send(q); } }, []); // eslint-disable-line
  const submit = () => { const t = text.trim(); if (t) { setText(''); send(t); } };
  return (
    <section className="concierge">
      <section className="chat">
        <header className="chat-head">
          <span className="agent-badge"><SparklesIcon width={18} height={18} /></span>
          <span className="who"><b>CityCare Staff Assistant</b><em><StatusDot variant="success" isPulsing label="online" /> Reads live hospital records</em></span>
          <Badge label="Decision support" variant="info" />
        </header>
        <section className="chat-body">
          <AnimatePresence initial={false}>
            {msgs.map((m, i) => (
              <motion.section key={i} className={`row ${m.who}`} initial={{opacity: 0, y: 12}} animate={{opacity: 1, y: 0}} transition={{duration: 0.4, ease: EASE}}>
                {m.who === 'ai' ? <span className="mini-av"><SparklesIcon width={14} height={14} /></span> : null}
                <section className={`bubble ${m.who}`}>{m.text}<Result tool={m.tool} data={m.data} />{m.label ? <small className="fine">{m.label}</small> : null}</section>
              </motion.section>))}
          </AnimatePresence>
          {busy ? <section className="row ai"><span className="mini-av"><SparklesIcon width={14} height={14} /></span><section className="bubble ai"><Typing /></section></section> : null}
          <span ref={end} />
        </section>
        {msgs.length < 2 ? <section className="chips">{(SUGGEST[kind]).map(q => <button key={q} className="chip" onClick={() => send(q)}>{q}</button>)}</section> : null}
        <footer className="composer">
          <input value={text} onChange={e => setText(e.target.value)} onKeyDown={e => e.key === 'Enter' && submit()} placeholder={me.role === 'doctor' ? "Ask anything, e.g. what's my schedule today?" : 'Ask anything about the schedule or patients'} aria-label="Message" />
          <button className="send" onClick={submit} disabled={busy || !text.trim()} aria-label="Send"><PaperAirplaneIcon width={18} height={18} /></button>
        </footer>
      </section>
      <aside className="side">
        <section className="side-card"><h4>How this works</h4><ol><li>A language model reads your question and picks one tool.</li><li>The tool calls the hospital services with your own sign-in, so you only see what your role allows.</li><li>The model words the answer from those results only.</li></ol></section>
        <section className="side-card"><h4>Under the hood</h4>
          {last ? (<>
            <ul className="kv"><li><span>Language model</span><b>{last.llm?.model || 'none'}</b></li><li><span>Runs on</span><b>{last.llm?.provider || '-'}</b></li><li><span>Tool</span><b>{title(last.tool)}</b></li><li><span>Answer</span><b>{last.grounded ? 'Model, checked' : 'Data only'}</b></li>{last.llm?.total_ms ? <li><span>Response</span><b>{(last.llm.total_ms / 1000).toFixed(1)} s</b></li> : null}</ul>
            <ol className="pipe">{(last.steps || []).map(([k, v], i) => <motion.li key={`${i}${v}`} initial={{opacity: 0, x: -6}} animate={{opacity: 1, x: 0}} transition={{delay: i * 0.12, ease: EASE}}><b>{k}</b><em>{v}</em></motion.li>)}</ol>
          </>) : <p className="muted">Ask a question to see the model and tools at work.</p>}
        </section>
        <section className="side-card"><h4>Safety</h4><p className="muted">Medicine answers are reference information from the hospital formulary and drug notes. They are never orders, and the prescribing decision stays with the clinician.</p></section>
      </aside>
    </section>
  );
}
