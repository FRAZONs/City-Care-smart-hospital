import React, {useEffect, useState} from 'react';
import {motion, useScroll, useTransform} from 'motion/react';
import {HeartIcon} from '@heroicons/react/24/outline';
import Aurora from './rb/Aurora.jsx';
import BlurText from './rb/BlurText.jsx';
import CountUp from './rb/CountUp.jsx';
import SpotlightCard from './rb/SpotlightCard.jsx';
import {EASE, Ecg} from './ui.jsx';

const up = (delay = 0) => ({initial: {opacity: 0, y: 28}, whileInView: {opacity: 1, y: 0}, viewport: {once: true, margin: '-80px'}, transition: {duration: 0.8, delay, ease: EASE}});

const DEPTS = [['Dermatology', 'Skin, hair and nails', 'Book online'], ['General medicine', 'Primary and preventive care', 'Book online'], ['Cardiology', 'Heart and circulation', 'Book online'], ['Paediatrics', 'Care for infants and children', 'Book online'], ['Emergency', 'Open 24 hours, every day', 'Walk in'], ['Laboratory and pharmacy', 'In-house, results to your record', 'On site']];
const STEPS = [['Tell us what you need', 'Type it the way you would say it: "a skin doctor tomorrow morning". No forms, no phone queue.'], ['The concierge finds a time', 'An AI agent checks every dermatology roster and proposes the earliest free slots.'], ['You confirm, nothing is assumed', 'Nothing is booked until you say yes. The slot is then locked so it cannot be double booked.'], ['The whole team is in the loop', 'Reception sees the booking at once, the doctor\'s schedule updates, and you get a confirmation and reminders.']];
const TEAM = [['Patients', 'Book, reschedule and view your own records and reminders.'], ['Reception', 'Register patients, check them in and run the front desk with a live booking queue.'], ['Doctors', 'See today\'s schedule, record encounters and approve AI-drafted summaries.'], ['Nurses', 'Capture vitals, triage and manage ward beds.'], ['Laboratory', 'Receive orders, enter results and flag critical values within a minute.'], ['Pharmacy and billing', 'Check interactions and stock; itemised invoices and insurance pre-checks.']];

function Nav({onSignIn, onRegister}) {
  const [s, setS] = useState(false); useEffect(() => { const f = () => setS(window.scrollY > 40); f(); window.addEventListener('scroll', f); return () => window.removeEventListener('scroll', f); }, []);
  return (
    <motion.header className={`nav ${s ? 'scrolled' : ''}`} initial={{y: -30, opacity: 0}} animate={{y: 0, opacity: 1}} transition={{duration: 0.7, ease: EASE}}>
      <span className="brand"><HeartIcon width={22} height={22} /> CityCare</span>
      <nav className="links"><a href="#about">About</a><a href="#departments">Departments</a><a href="#booking">How booking works</a><a href="#team">Care team</a></nav>
      <span className="nav-cta"><button className="btn ghost" onClick={onSignIn}>Sign in</button><button className="btn solid" onClick={onRegister}>Register</button></span>
    </motion.header>
  );
}

export default function Home({onSignIn, onRegister}) {
  useEffect(() => { const t = new URLSearchParams(window.location.search).get('scroll'); if (t) setTimeout(() => document.getElementById(t)?.scrollIntoView(), 600); }, []);
  const {scrollY} = useScroll(); const lift = useTransform(scrollY, [0, 600], [0, -80]); const fade = useTransform(scrollY, [0, 500], [1, 0.2]);
  return (
    <main className="site">
      <Nav onSignIn={onSignIn} onRegister={onRegister} />
      <section className="stage hero-full">
        <section className="aurora-layer"><Aurora colorStops={['#0E59E2', '#22B4F2', '#2DD4BF']} amplitude={1.2} blend={0.6} speed={0.5} height={0.8} /></section>
        <motion.section className="above hero-inner ink" style={{y: lift, opacity: fade}}>
          <motion.span className="eyebrow" initial={{opacity: 0}} animate={{opacity: 1}} transition={{delay: 0.2, duration: 0.8}}>CityCare Multi-Specialty Hospital</motion.span>
          <BlurText text="Care that moves at the speed of you." className="h-display center" delay={110} animateBy="words" />
          <motion.p className="lede center" initial={{opacity: 0, y: 14}} animate={{opacity: 1, y: 0}} transition={{delay: 0.9, duration: 0.8, ease: EASE}}>A 300-bed hospital with four outpatient blocks, a 24-hour emergency department and in-house laboratory and pharmacy, now connected end to end and assisted by AI.</motion.p>
          <motion.section className="cta-row" initial={{opacity: 0, y: 14}} animate={{opacity: 1, y: 0}} transition={{delay: 1.1, duration: 0.8, ease: EASE}}>
            <button className="btn solid lg" onClick={onRegister}>Become a patient</button><button className="btn glass lg" onClick={onSignIn}>Sign in</button>
          </motion.section>
          <motion.section className="stats center" initial={{opacity: 0}} animate={{opacity: 1}} transition={{delay: 1.4, duration: 1}}>
            {[[300, '', 'beds'], [2000, '+', 'outpatient visits a day'], [24, '/7', 'emergency care'], [4, '', 'outpatient blocks']].map(([n, sfx, l]) => <span key={l}><b><CountUp to={n} duration={2.2} separator="," suffix={sfx} /></b><em>{l}</em></span>)}
          </motion.section>
        </motion.section>
        <Ecg className="ecg-login" />
      </section>

      <section className="band" id="about">
        <motion.section {...up()} className="band-head"><span className="kicker">About us</span><h2>One hospital. One record. One calm experience.</h2><p>Appointments, records, laboratory, pharmacy, billing and beds used to live in separate systems, so patients repeated themselves and teams found problems late. CityCare now runs on a single connected platform. Every department keeps its own data, shares facts through events, and is watched around the clock.</p></motion.section>
        <section className="trio">
          {[['Connected', 'Each department owns its data and tells the others what happened, so reception, doctors and labs see the same truth within moments.'], ['Assisted by AI', 'Agents book, triage, draft summaries and flag results. They prepare the work and explain their reasoning.'], ['Decided by people', 'Anything clinical needs a clinician\'s approval, and every access to a record is audited.']].map(([h, t], i) => (
            <motion.section key={h} {...up(i * 0.12)} className="blk"><SpotlightCard theme="light" spotlightColor="#0E59E2"><span className="num">0{i + 1}</span><h3>{h}</h3><p>{t}</p></SpotlightCard></motion.section>))}
        </section>
      </section>

      <section className="band alt" id="departments">
        <motion.section {...up()} className="band-head"><span className="kicker">Departments</span><h2>Specialists across every outpatient block</h2></motion.section>
        <section className="grid3">
          {DEPTS.map(([n, d, tag], i) => (
            <motion.section key={n} {...up((i % 3) * 0.1)} className="blk"><SpotlightCard theme="light" spotlightColor="#22B4F2"><h3>{n}</h3><p>{d}</p><span className={`tag ${tag === 'Book online' ? 'on' : ''}`}>{tag}</span></SpotlightCard></motion.section>))}
        </section>
      </section>

      <section className="band" id="booking">
        <motion.section {...up()} className="band-head"><span className="kicker">Smart booking</span><h2>From a sentence to a confirmed visit in seconds</h2><p>Our concierge agent handles the whole conversation while every other department stays informed, without anyone being interrupted.</p></motion.section>
        <section className="steps">
          {STEPS.map(([h, t], i) => (<motion.section key={h} {...up(i * 0.1)} className="step"><span className="dot">{i + 1}</span><section><h3>{h}</h3><p>{t}</p></section></motion.section>))}
        </section>
      </section>

      <section className="band alt" id="team">
        <motion.section {...up()} className="band-head"><span className="kicker">The care team</span><h2>A workspace for every role</h2></motion.section>
        <section className="grid3">
          {TEAM.map(([n, d], i) => (<motion.section key={n} {...up((i % 3) * 0.1)} className="blk"><SpotlightCard theme="light" spotlightColor="#0E59E2"><h3>{n}</h3><p>{d}</p></SpotlightCard></motion.section>))}
        </section>
      </section>

      <section className="stage cta">
        <section className="aurora-layer"><Aurora colorStops={['#0E59E2', '#2DD4BF', '#22B4F2']} amplitude={0.9} blend={0.7} speed={0.4} height={0.9} /></section>
        <motion.section {...up()} className="above ink cta-in"><h2 className="h-cta">Your health record, finally in one place.</h2><p className="lede center">Register in a minute and book your first visit by simply asking.</p><section className="cta-row"><button className="btn solid lg" onClick={onRegister}>Create your account</button><button className="btn glass lg" onClick={onSignIn}>I already have one</button></section></motion.section>
      </section>
      <footer className="foot"><span>CityCare Multi-Specialty Hospital (fictional) · Training environment, synthetic data only</span><span>AI output is decision support and never a diagnosis.</span></footer>
    </main>
  );
}
