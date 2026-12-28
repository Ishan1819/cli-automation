import {
  ArrowDown,
  ArrowRight,
  CalendarDays,
  Clock3,
  HeartPulse,
  MessageCircle,
  ShieldCheck,
} from "lucide-react";

const services = [
  {
    icon: CalendarDays,
    title: "Appointments, made simple",
    description: "Choose your doctor, pick a time, and keep your upcoming visits in view.",
  },
  {
    icon: HeartPulse,
    title: "Your care history",
    description: "Find visit notes and follow-up information together in your patient space.",
  },
  {
    icon: Clock3,
    title: "A little more flexibility",
    description: "Join the smart waitlist and hear about earlier appointment openings.",
  },
  {
    icon: MessageCircle,
    title: "Clinic help when you need it",
    description: "Ask the clinic assistant about appointments and everyday reception questions.",
  },
];

export default function PatientLandingPage({ onOpenPortal }) {
  return (
    <div className="patient-home">
      <header className="patient-home-header">
        <a className="patient-home-brand" href="#top" aria-label="Clinic Automation home">
          <span className="patient-home-brand-mark"><HeartPulse size={19} strokeWidth={1.8} /></span>
          <span>Aetheris</span>
        </a>
        <nav className="patient-home-nav" aria-label="Main navigation">
          <a href="#care">Your care</a>
          <a href="#how-it-works">How it works</a>
        </nav>
        <button className="patient-home-nav-cta" onClick={onOpenPortal}>
          Patient portal <ArrowRight size={15} />
        </button>
      </header>

      <main id="top">
        <section className="patient-hero">
          <div className="patient-hero-copy">
            <p className="patient-eyebrow"><span /> A calmer way to manage your care</p>
            <h1>Good care.<br /><em>Made easier.</em></h1>
            <p className="patient-hero-description">
              Book appointments, keep track of your visits, and stay connected with your clinic—all in one thoughtful space.
            </p>
            <div className="patient-hero-actions">
              <button className="patient-primary-cta" onClick={onOpenPortal}>
                Continue to patient portal <ArrowRight size={17} />
              </button>
              <a className="patient-text-cta" href="#care">
                Explore patient services <ArrowDown size={15} />
              </a>
            </div>
            <div className="patient-hero-reassurance">
              <ShieldCheck size={16} />
              <span>Private access with a one-time email code</span>
            </div>
          </div>

          <div className="patient-hero-art" aria-label="Patient portal appointment preview">
            <div className="patient-orbit patient-orbit-one" />
            <div className="patient-orbit patient-orbit-two" />
            <div className="patient-art-leaf patient-art-leaf-one" />
            <div className="patient-art-leaf patient-art-leaf-two" />
            <div className="patient-appointment-card">
              <div className="patient-appointment-card-top">
                <span className="patient-mini-mark"><HeartPulse size={17} /></span>
                <span className="patient-preview-label">PATIENT PORTAL PREVIEW</span>
                <span className="patient-online-dot" />
              </div>
              <p className="patient-appointment-heading">Care, at a glance</p>
              <div className="patient-preview-appointment">
                <div className="patient-preview-date"><CalendarDays size={18} /></div>
                <div className="patient-preview-details">
                  <strong>Appointments</strong>
                  <span><Clock3 size={13} /> Your schedule, in one place</span>
                </div>
                <ArrowRight className="patient-preview-check" size={16} />
              </div>
              <div className="patient-preview-footer">
                <span className="patient-preview-avatar">+</span>
                <span>Appointments, visit history & more</span>
              </div>
            </div>
            <div className="patient-art-caption">
              <span className="patient-caption-line" />
              Thoughtful tools for every step
            </div>
          </div>
        </section>

        <section className="patient-care-section" id="care">
          <div className="patient-section-heading">
            <p className="patient-eyebrow">YOUR CARE, CONNECTED</p>
            <h2>More time for what matters.</h2>
            <p>Simple, useful tools to help you feel prepared before and after each visit.</p>
          </div>
          <div className="patient-service-grid">
            {services.map(({ icon: Icon, title, description }, index) => (
              <article className="patient-service-card" key={title} style={{ "--card-index": index }}>
                <span className="patient-service-icon"><Icon size={20} strokeWidth={1.7} /></span>
                <h3>{title}</h3>
                <p>{description}</p>
                <span className="patient-service-arrow"><ArrowRight size={16} /></span>
              </article>
            ))}
          </div>
        </section>

        <section className="patient-how-section" id="how-it-works">
          <div className="patient-how-copy">
            <p className="patient-eyebrow">A SIMPLE FIRST STEP</p>
            <h2>Your clinic is just a code away.</h2>
            <p>Enter your email and we’ll send a secure one-time code. No patient password to remember.</p>
          </div>
          <div className="patient-how-steps">
            <div><span>01</span><p>Enter your email</p></div>
            <div><span>02</span><p>Verify your one-time code</p></div>
            <div><span>03</span><p>Manage your care</p></div>
          </div>
          <button className="patient-how-cta" onClick={onOpenPortal}>
            Open patient portal <ArrowRight size={17} />
          </button>
        </section>
      </main>

      <footer className="patient-home-footer">
        <a className="patient-home-brand" href="#top">
          <span className="patient-home-brand-mark"><HeartPulse size={17} strokeWidth={1.8} /></span>
          <span>Aetheris</span>
        </a>
        <p>Thoughtful care, made a little easier.</p>
        <span className="patient-footer-note"><ShieldCheck size={14} /> Patient-first, always</span>
      </footer>
    </div>
  );
}
