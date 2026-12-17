import React, {useEffect, useRef, useState} from 'react';
import {motion, AnimatePresence} from 'motion/react';
import {PaperAirplaneIcon, SparklesIcon, CheckIcon} from '@heroicons/react/24/solid';
import {Badge} from '@astryxdesign/core/Badge';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {api, EASE, Typing, Avatar, prettySlot, title} from './ui.jsx';

const SUGGEST = ['I need a skin doctor tomorrow morning', 'Book me a heart check-up this week', 'What are the visiting hours?', 'I have chest pain and shortness of breath'];
const LOOP = [['Slot reserved', 'The slot is locked so it cannot be double booked'], ['Front desk and doctor schedule updated', 'Reception and the doctor see it live, no calls needed'], ['Confirmation sent', 'SMS confirmation delivered to you'], ['Reminders scheduled', '24 hours and 2 hours before the visit']];

function Tick({done}) { return <span className={`tick ${done ? 'done' : ''}`}>{done ? <CheckIcon width={12} height={12} /> : null}</span>; }

function BookedCard({booked, doctor}) {
  const [t, setT] = useState(null);
  useEffect(() => {
    let n = 0, stop = false;
    const poll = async () => { try { const r = await api(`/ui/trace/${booked.id}`); if (stop) return; setT(r); const tp = r.notifications.map(x => x.template); if (!(tp.includes('appointment_confirmation') && tp.includes('reminder_24h')) && ++n < 8) setTimeout(poll, 1000); } catch { /* ignore */ } };
    poll(); return () => { stop = true; };
  }, [booked.id]);
  const tp = (t?.notifications || []).map(x => x.template);
  const done = [!!t, t?.appointment?.status === 'booked', tp.includes('appointment_confirmation'), tp.includes('reminder_24h') || tp.includes('reminder_2h')];
  return (
    <motion.section className="booked" initial={{opacity: 0, y: 14, scale: 0.98}} animate={{opacity: 1, y: 0, scale: 1}} transition={{duration: 0.6, ease: EASE}}>
      <section className="booked-top">
        <svg width="46" height="46" viewBox="0 0 46 46"><circle cx="23" cy="23" r="21" fill="none" stroke="#12B76A" strokeWidth="2.5" className="draw" /><path d="M14 24 l7 7 l12 -14" fill="none" stroke="#12B76A" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" className="draw d2" /></svg>
        <section><b>Booking confirmed</b><span>{doctor || 'Your doctor'} · {prettySlot(booked.slot)}</span><em>Reference {booked.id}</em></section>
      </section>
      <section className="loop-title">The care team is in the loop</section>
      <ul className="loop">{LOOP.map(([h, d], i) => <motion.li key={h} initial={{opacity: 0, x: -8}} animate={{opacity: 1, x: 0}} transition={{delay: 0.4 + i * 0.25, duration: 0.5, ease: EASE}}><Tick done={done[i]} /><span><b>{h}</b><em>{d}</em></span></motion.li>)}</ul>
    </motion.section>
  );
}

export default function Concierge({name}) {
  const first = (name || '').split(' ')[0] || 'there';
  const [msgs, setMsgs] = useState([{who: 'ai', text: `Hi ${first}, I'm your CityCare concierge. Tell me what you need and I'll take care of the booking. Nothing is confirmed until you say so.`}]);
  const [text, setText] = useState(''); const [sid, setSid] = useState(null); const [busy, setBusy] = useState(false);
  const [slots, setSlots] = useState([]); const [pick, setPick] = useState(null); const [last, setLast] = useState(null); const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({behavior: 'smooth', block: 'end'}); }, [msgs, slots, pick, busy]);

  const send = async (message, extra = {}, show = true) => {
    setBusy(true); if (show && message) setMsgs(m => [...m, {who: 'me', text: message}]);
    try {
      const j = await api('/ui/concierge/chat', {method: 'POST', body: {message, session_id: sid, ...extra}});
      setSid(j.session_id); setLast(j); const o = j.result?.output || {};
      if (o.proposed_slots) { setSlots(o.proposed_slots); setPick(null); }
      if (o.booked) { setSlots([]); setPick(null); }
      setMsgs(m => [...m, {who: 'ai', text: o.reply || o.guidance || o.message || (o.booked ? 'Your appointment is booked.' : 'Done.'), booked: o.booked, doctor: o.booked ? (slots[pick]?.doctor) : undefined, escalate: j.status === 'blocked' || j.status === 'escalated'}]);
    } catch (e) { setMsgs(m => [...m, {who: 'ai', text: `I couldn't complete that: ${e.message}`}]); }
    setBusy(false);
  };
  const auto = useRef({q: false, pick: false, confirm: false}); const qs = new URLSearchParams(window.location.search);
  useEffect(() => { const q = qs.get('q'); if (q && !auto.current.q) { auto.current.q = true; send(q); } }, []); // eslint-disable-line
  useEffect(() => {
    if (qs.get('demo') !== 'book' || busy) return;
    if (slots.length && pick === null && !auto.current.pick) { auto.current.pick = true; choose(0); }
    else if (pick !== null && !auto.current.confirm) { auto.current.confirm = true; setTimeout(confirm, 600); }
  }, [slots, pick, busy]); // eslint-disable-line
  const submit = () => { const t = text.trim(); if (t) { setText(''); send(t); } };
  const choose = i => { setPick(i); send(`I'll take ${prettySlot(slots[i].slot)} with ${slots[i].doctor}`, {selection: i, confirmed: false}, true); };
  const confirm = () => send('Yes, confirm it', {selection: pick, confirmed: true}, true);

  return (
    <section className="concierge">
      <section className="chat">
        <header className="chat-head">
          <span className="agent-badge"><SparklesIcon width={18} height={18} /></span>
          <span className="who"><b>CityCare Concierge</b><em><StatusDot variant="success" isPulsing label="online" /> AI assistant · you always confirm</em></span>
          <Badge label="Decision support" variant="info" />
        </header>
        <section className="chat-body">
          <AnimatePresence initial={false}>
            {msgs.map((m, i) => (
              <motion.section key={i} className={`row ${m.who}`} initial={{opacity: 0, y: 12}} animate={{opacity: 1, y: 0}} transition={{duration: 0.4, ease: EASE}}>
                {m.who === 'ai' ? <span className="mini-av"><SparklesIcon width={14} height={14} /></span> : null}
                <section className={`bubble ${m.who} ${m.escalate ? 'alert' : ''}`}>{m.text}{m.booked ? <BookedCard booked={m.booked} doctor={m.doctor} /> : null}</section>
              </motion.section>))}
          </AnimatePresence>
          {slots.length && !busy ? (
            <motion.section className="slots" initial={{opacity: 0, y: 10}} animate={{opacity: 1, y: 0}} transition={{duration: 0.5, ease: EASE}}>
              <span className="slots-title">Available times</span>
              <section className="slot-grid">
                {slots.map((s, i) => (
                  <button key={i} className={`slot ${pick === i ? 'on' : ''}`} onClick={() => choose(i)}>
                    <Avatar name={s.doctor} tone="teal" /><span><b>{s.doctor}</b><em>{title(s.department)}</em></span><span className="when">{prettySlot(s.slot)}</span>
                  </button>))}
              </section>
              {pick !== null ? <motion.button className="confirm" initial={{opacity: 0, scale: 0.96}} animate={{opacity: 1, scale: 1}} onClick={confirm}>Confirm booking with {slots[pick].doctor}</motion.button> : null}
            </motion.section>) : null}
          {busy ? <section className="row ai"><span className="mini-av"><SparklesIcon width={14} height={14} /></span><section className="bubble ai"><Typing /></section></section> : null}
          <span ref={end} />
        </section>
        {msgs.length < 2 ? <section className="chips">{SUGGEST.map(q => <button key={q} className="chip" onClick={() => send(q)}>{q}</button>)}</section> : null}
        <footer className="composer">
          <input value={text} onChange={e => setText(e.target.value)} onKeyDown={e => e.key === 'Enter' && submit()} placeholder="Ask for anything, e.g. a skin doctor tomorrow morning" aria-label="Message" />
          <button className="send" onClick={submit} disabled={busy || !text.trim()} aria-label="Send"><PaperAirplaneIcon width={18} height={18} /></button>
        </footer>
      </section>
      <aside className="side">
        <section className="side-card"><h4>How this works</h4><ol><li>You describe what you need in your own words.</li><li>A language model understands you, then the orchestrator hands the task to the concierge agent (A2A), which searches live doctor rosters with its tools.</li><li>You choose a time and confirm. Only then is it booked.</li><li>Reception, the doctor and notifications update on their own.</li></ol></section>
        <section className="side-card"><h4>Under the hood</h4>
          {last ? (<>
            <ul className="kv"><li><span>Language model</span><b>{last.llm?.model || 'none'}</b></li><li><span>Runs on</span><b>{last.llm?.provider || '-'}</b></li><li><span>Agent</span><b>{title(last.agent)}</b></li><li><span>Autonomy</span><b>{last.result?.autonomy || 'L3'}</b></li>{last.llm?.intent ? <li><span>Understood</span><b>{last.llm.intent}{last.llm.department ? ` · ${last.llm.department.replace('_', ' ')}` : ''}</b></li> : null}{last.llm?.total_ms ? <li><span>Response</span><b>{(last.llm.total_ms / 1000).toFixed(1)} s</b></li> : null}<li><span>Trace</span><b className="mono">{last.correlation_id || '-'}</b></li></ul>
            <ol className="pipe">{(last.pipeline || []).map(([k, v], i) => <motion.li key={`${i}${v}`} initial={{opacity: 0, x: -6}} animate={{opacity: 1, x: 0}} transition={{delay: i * 0.12, ease: EASE}}><b>{k}</b><em>{v}</em></motion.li>)}</ol>
          </>) : <p className="muted">Send a message to see the model, agent and tools at work.</p>}
          {last?.result?.label ? <p className="muted">{last.result.label}</p> : null}
        </section>
        <section className="side-card"><h4>Safety</h4><p className="muted">Red-flag symptoms are escalated to a nurse before any model runs. The assistant never diagnoses and only sees your own records.</p></section>
      </aside>
    </section>
  );
}
