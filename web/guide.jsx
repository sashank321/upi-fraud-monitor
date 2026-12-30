import { useState } from "react";
import { Icon } from "./icons.jsx";
import { role, money, displayMoney, api, useFeed, Card, Intro, Notice } from "./common.jsx";

const walkthroughSteps = [
  { icon: "send", label: "Confirm" }, { icon: "rules", label: "Screen" },
  { icon: "flag", label: "Decide" }, { icon: "check", label: "Resolve" },
];

const walkthroughs = [{
  name: "Routine canteen payment", detail: "Familiar recipient", recipient: "Campus Canteen", amount: 45000, outcome: "Credited",
  steps: [
    ["The payer confirms", "The payer checks the name, UPI ID and amount, then slides to pay."],
    ["The rules find nothing unusual", "The amount, recent activity, phone and recipient account all look ordinary. Laya’s opinion is recorded."],
    ["Fixed rules clear it", "The same facts always give the same answer. No AI model decides."],
    ["The receiver gets the credit", "The reserved money moves to the canteen, usually within about a second."],
  ],
}, {
  name: "Unusually large payment", detail: "The payer is asked first", recipient: "Campus Canteen", amount: 4500000, outcome: "Credited",
  steps: [
    ["The app explains and asks", "₹45,000 is far above the usual ₹485. Before any money moves, the payer sees why and is asked if someone is telling them to pay."],
    ["The answer is recorded", "If they are unsure, the app tells them to stop. Here they confirm it is their own decision."],
    ["The payment waits", "Above ₹20,000 it waits before credit, so a pressured person has time to think. They can cancel or report it."],
    ["The receiver gets the credit", "Nobody cancelled, so the money moves. A genuine large payment is delayed, not refused."],
  ],
}, {
  name: "Reported account", detail: "Others reported a scam", recipient: "New recipient", amount: 70000, outcome: "Returned",
  steps: [
    ["The app warns the payer", "Three people reported this account and it is 21 days old. The payer sees this before paying."],
    ["The payer still wants to pay", "Their confirmation cannot clear a scam report."],
    ["Fixed rules return it", "A scam report, a swapped QR code two shops confirmed, or a phone nobody confirmed always returns the payment."],
    ["The money goes back", "The payer sees the reason straight away. Bank staff can ask six AI reviewers for a second opinion, which cannot change the decision."],
  ],
}];

const researchSources = [
  {
    type: "Distinguished Paper · USENIX Security 2026", title: "Confirming Payments in Rwandan Mobile Money Systems",
    finding: "Adewusi and colleagues interviewed 30 business owners and employees. Shops often checked the customer’s phone instead of their own. Of the 30, 24 supported a secret only the shop knows on the customer’s screen, and 26 found alerts on employees’ phones promising.",
    response: "Each shop gets a new picture and number every day, shown on the customer’s paid screen. A helper’s phone can hear payments arrive without seeing the balance.",
    links: [["Read the paper", "https://www.usenix.org/conference/usenixsecurity26/presentation/adewusi"]],
  }, {
    type: "Peer-reviewed study · ACM COMPASS 2021", title: "“Who is protecting us? No one!” Low-income Indian merchants",
    finding: "Jain, Varanasi and Dell studied 24 merchants and 10 agents. Twelve merchants had been shown fake payment screens, and three had a scammer’s QR code pasted over theirs. One noticed only when his payment messages stopped.",
    response: "The app checks the counter code, warns when payments stop and announces each credit aloud.",
    links: [["Find the paper", "https://dl.acm.org/doi/10.1145/3460112.3471961"]],
  }, {
    type: "Working paper · University of Nottingham, 2023", title: "Preventing Payments Fraud in the FinTech Era",
    finding: "In an experiment, 8,958 UK adults completed all payment tasks. Clear buttons to cancel or postpone, with warnings only on risky payments, cut fraudulent payments from 22% to 4%. Genuine payments fell from 57% to 50%. Warning text alone did much less.",
    response: "Before an unusual payment, stopping and saving for later are the most visible choices.",
    links: [["Read the paper", "https://www.nottingham.ac.uk/cedex/documents/papers/cedex-discussion-paper-2023-08.pdf"]],
  }, {
    type: "Randomised trial · Uganda, 2026", title: "Building Critical Capabilities to Combat Digital Financial Fraud",
    finding: "Bird and Mazer tested an audio practice game with 27,162 mobile money users. Six to nine months later, trained users lost 20% less money to fraud. The same reminders without practice did nothing.",
    response: "Shops and payers can practise with six short spoken stories. Half are genuine, so people do not learn to refuse everything.",
    links: [["Read the brief", "https://gasa.org/hubfs/Uganda_IVR_Fraud_Policy_Brief.pdf"]],
  }, {
    type: "Peer-reviewed study · ACM ASIA CCS 2026", title: "“To Pay or Not to Pay?” Nudges in UPI apps",
    finding: "Forty-six people in India tried payments in a simulated UPI app. They decided correctly 83% of the time with nudges and 65% without. They rated coloured trust badges highest.",
    response: "The app warns about new and reported recipients. It has no green badge, because in our test payments that badge would have sat on 16 risky and 14 ordinary payments.",
    links: [["Read the paper", "https://doi.org/10.1145/3779208.3785285"]],
  }, {
    type: "Peer-reviewed study · USENIX Security 2025", title: "Security and Privacy Advice for UPI Users in India",
    finding: "Mungara, Sri Ramulu and Acar interviewed 26 UPI users and reviewed 16 sources of safety advice. They found gaps between what users understood and the guidance available to them.",
    response: "The sender checks the beneficiary and amount before confirming and can report suspicious requests in plain language.",
    links: [["Read the paper", "https://www.usenix.org/conference/usenixsecurity25/presentation/mungara"]],
  }, {
    type: "Consultation · RBI, April 2026", title: "Exploring safeguards in digital payments to curb frauds",
    finding: "The RBI paper discusses payments customers authorize under deception. It considers delayed credit for selected payments, extra safeguards and controls customers can set themselves.",
    response: "The simulator reserves funds for review, gives the sender a cancellation window and includes spending limits and a Stop Switch.",
    links: [["Read the RBI discussion paper", "https://rbi.org.in/Scripts/PublicationsView.aspx?id=23810"]],
  }, {
    type: "Payment network guidance · NPCI", title: "Beneficiary verification and settlement",
    finding: "NPCI’s circular for covered payment flows requires the pre-payment interface to display the ultimate beneficiary name. NPCI also describes clearing and settlement between participating banks.",
    response: "The sender reviews the recipient’s name and UPI ID. The receiver verifies the recorded credit using the payment reference.",
    links: [["Beneficiary verification circular", "https://www.npci.org.in/uploads/UPI_OC_No_101_A_FY_2025_26_Strengthening_beneficiary_name_verification_and_display_during_UPI_transactions_eb7bd7ed72.pdf"],
      ["UPI settlement process", "https://www.npci.org.in/uploads/UPI_Settlement_Process_256f73e1df.pdf"]],
  }, {
    type: "Standards and research · RBI", title: "Failed payments, reversals and fraud",
    finding: "RBI’s payment reports describe adoption and fraud evidence. Its failed-transaction framework distinguishes missing beneficiary credit from missing merchant confirmation.",
    response: "The demo shows pending, credited and returned funds as separate states. It returns a simulated reservation before credit posts.",
    links: [["Report on Currency and Finance", "https://www.rbi.org.in/scripts/PublicationsView.aspx?id=22459"],
      ["Failed-transaction framework", "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11693"]],
  }, {
    type: "Published app guidance", title: "How Google Pay, PhonePe and Paytm address fraud",
    finding: "Google Pay describes temporary blocks for suspicious device activity. PhonePe says it scores transactions and blocks high-risk payments. Paytm explains how users can recognize suspect requests and protect credentials.",
    response: "The demo explains its own holds and lets users verify the receiving ledger. The providers’ scoring models and thresholds are private.",
    links: [["Google Pay", "https://support.google.com/pay/india/answer/17165523?hl=en-IN"],
      ["PhonePe", "https://www.phonepe.com/trust-and-safety/"], ["Paytm", "https://paytm.com/support/money-transfers/paytm-safe-secure-money-transfer-tips"]],
  }, {
    type: "Community reports · Reddit", title: "Scams people reported encountering",
    finding: "Reports described deceptive requests to receive money, fake payment proof and requests to redirect refunds. These accounts supply scenario ideas and carry self-reporting and selection bias.",
    response: "The benchmark uses synthetic scenarios, and the sender can report coercion. The receiver can distinguish a real posted credit from a screenshot or claim.",
    links: [["Marketplace payment report", "https://www.reddit.com/r/IsThisAScamIndia/comments/1vfx39r/help_i_lost_9300_in_an_olx_upi_qr_code_scam/"],
      ["Fake receipt report", "https://www.reddit.com/r/Chennai/comments/1qo3e23/psa_got_scammed_using_a_fake_upi_app_please_be/"],
      ["Redirected refund report", "https://www.reddit.com/r/LegalAdviceIndia/comments/1teunm2/random_person_sent_me_600_on_upi_and_now_multiple/"]],
  },
];

function GuideResearch() {
  return <section className="guide-section" aria-labelledby="guide-research">
    <div className="guide-section-heading"><h2 id="guide-research">Research and sources</h2>
      <p>Open a source to see what it says and how it informed the simulator.</p></div>
    <div className="guide-agents guide-research-list">{researchSources.map((source) => <Card key={source.title} className="guide-agent">
      <details><summary><span><small>{source.type}</small><strong>{source.title}</strong></span>
        <span className="guide-expand" aria-hidden="true">+</span></summary>
        <div className="guide-disclosure guide-research-detail"><p>{source.finding}</p><p><strong>In the simulator</strong><br />{source.response}</p>
          <div className="guide-source-links">{source.links.map(([label, href]) => <a key={href} href={href} target="_blank" rel="noopener noreferrer">{label} ↗</a>)}</div>
        </div>
      </details>
    </Card>)}</div>
  </section>;
}

const results = [
  ["Original rules, no phone or account evidence", 21, 55, 46],
  ["Six AI reviewers with the new evidence", 64, 11, 133],
  ["One simple rule with the same evidence", 66, 14, 132],
];

function GuideBenchmark() {
  return <section className="guide-section" aria-labelledby="guide-benchmark">
    <div className="guide-section-heading"><h2 id="guide-benchmark">What testing showed</h2>
      <p>160 invented payments that were not used for tuning: 80 risky and 80 ordinary, tested on 26 December 2026.</p></div>
    <Card className="guide-results-detail"><table><thead><tr><th scope="col">Version</th><th scope="col">Risky stopped</th><th scope="col">Ordinary returned</th><th scope="col">Correct</th></tr></thead>
      <tbody>{results.map(([name, stopped, returned, correct]) => <tr key={name}><th scope="row">{name}</th><td>{stopped} of 80</td><td>{returned} of 80</td><td>{correct} of 160</td></tr>)}</tbody></table>
      <p className="guide-result-finding"><strong>Better evidence helped. More AI did not.</strong> The simple rule returns any payment with a phone or account concern, and it matches six reviewers. So fixed rules now decide, and the reviewers give a second opinion only when bank staff ask.</p>
      <p>The phone and account evidence is invented and largely drives these numbers. In independent synthetic data, new accounts were no likelier to belong to scammers, so the app no longer returns payments to them. That lowers its score on this table to 48 risky stopped and 11 ordinary returned. Nothing here has been tested on real fraud. The app now also asks the payer about unusual payments, and no simulation can show how pressured people answer.</p>
      <p><a href="https://github.com/sashank321/upi-fraud-monitor/blob/main/docs/PIPELINE-COMPARISON.md" target="_blank" rel="noopener noreferrer">Full method and limits ↗</a></p></Card>
  </section>;
}

function GuideWalkthrough() {
  const [scenario, setScenario] = useState(0);
  const [step, setStep] = useState(0);
  const sample = walkthroughs[scenario];
  const [title, description] = sample.steps[step];
  const settled = sample.outcome === "Credited";
  const resolved = step === walkthroughSteps.length - 1;
  const steps = sample.report ? ["Request", "Recipient", "Report", "Outcome"].map((label, i) => ({ ...walkthroughSteps[i], label })) : walkthroughSteps;
  const status = resolved ? sample.outcome : sample.report ? "No debit" : settled && step === 2 ? "Cleared to post" : "Reserved";
  const location = resolved || sample.report ? (settled ? `${sample.recipient} balance` : "Sender’s available balance") : "Sender’s reserved balance";

  return <section className="guide-walkthrough" aria-labelledby="walkthrough-title">
    <div className="guide-section-heading"><h2 id="walkthrough-title">Payment walkthrough</h2><p>Choose a scenario. The walkthrough uses example transfers and leaves your balance untouched.</p></div>
    <div className="guide-scenarios" role="group" aria-label="Choose a payment scenario">{walkthroughs.map((option, index) =>
      <Card key={option.name} className="guide-scenario">
        <button type="button" aria-pressed={scenario === index} onClick={() => { setScenario(index); setStep(0); }}>
          <span><strong>{option.name}</strong><small>{option.detail}</small></span>
          <span className="guide-scenario-amount">{displayMoney(option.amount)}</span>
        </button>
      </Card>)}</div>
    <Card className="guide-run">
      <ol className="guide-steps" aria-label="Payment stages">{steps.map(({ icon, label }, index) => <li key={label}>
        <button type="button" aria-current={step === index ? "step" : undefined} onClick={() => setStep(index)}>
          <span aria-hidden="true"><Icon name={icon} /></span>{label}</button></li>)}</ol>
      <div className="guide-stage" aria-live="polite">
        <div className="guide-stage-copy"><h3>{title}</h3><p>{description}</p></div>
        <div className="guide-funds" data-outcome={resolved && settled ? "credited" : resolved ? "returned" : "pending"}>
          <span>{status}</span><strong>{displayMoney(sample.amount)}</strong><small>{location}</small>
        </div>
      </div>
      <div className="guide-step-actions">
        <button type="button" className="quiet" disabled={step === 0} onClick={() => setStep(step - 1)}>Previous</button>
        <button type="button" className="primary" onClick={() => setStep(resolved ? 0 : step + 1)}>
          {resolved ? "Restart walkthrough" : `Next · ${steps[step + 1].label}`}</button>
      </div>
    </Card>
  </section>;
}

export function Guide() {
  const { data, error } = useFeed("/api/guide");
  return <div className="guide-workspace"><Intro title="How it works" action={<div className="guide-jumps">
    <a className="quiet link-button guide-jump" href="#guide-research">Research and sources ↓</a>
    <a className="quiet link-button guide-jump" href="#guide-benchmark">Test results ↓</a></div>}>
    Follow a simulated UPI payment from confirmation to credit or reversal.</Intro><Notice error>{error}</Notice>
    <GuideWalkthrough />
    <section className="guide-section" aria-labelledby="guide-agents"><div className="guide-section-heading">
      <h2 id="guide-agents">Who makes each decision?</h2><p>Fixed rules decide every payment. An unusual one is explained to the payer, who is asked if someone is telling them to pay. A scam report, a confirmed swapped QR code or an unconfirmed new phone returns the payment. Laya’s opinion is recorded. Bank staff can ask six AI reviewers for a second opinion. Neither can move money.</p></div>
      <div className="guide-agents">{data?.agents.map((agent) => <Card key={agent.id} className="guide-agent">
        <details><summary><span><strong>{agent.name}</strong><small>{agent.id === "laya" ? "Recorded advice only" : "Second opinion when bank staff ask"}</small></span>
          <span className="guide-expand" aria-hidden="true">+</span></summary>
          <div className="guide-disclosure"><p>{agent.role}</p><code>{agent.model || "Awaiting provider configuration"}</code>
            {agent.fallback_model && <small className="fallback-label">Fallback · {agent.fallback_model}</small>}
            {agent.source && <a className="fallback-label" href={agent.source} target="_blank" rel="noopener noreferrer">View Laya source ↗</a>}</div>
        </details></Card>)}</div>
    </section>
    <GuideResearch />
    <GuideBenchmark />
    <section className="guide-section" aria-labelledby="guide-protections"><div className="guide-section-heading"><h2 id="guide-protections">Payment protections</h2></div>
      <div className="guide-protections">
        <Card><details><summary>Before you pay</summary><p>Check the recipient name and UPI ID. Report pressure in the Sender form. Use spending limits or the Stop Switch to control new transfers.</p>
          <a href="https://www.npci.org.in/fraud-awareness" target="_blank" rel="noopener noreferrer">NPCI fraud awareness ↗</a></details></Card>
        <Card><details><summary>While funds are reserved</summary><p>The sender can cancel a pending transfer. A large unusual payment waits before credit. An expired deadline returns the reservation.</p></details></Card>
        <Card><details><summary>Check what reached the receiver</summary><p>Use the reference shown in Sender to check Receiver’s ledger. Confirm credit before paying again or issuing a refund.</p>
          <a href="https://www.npci.org.in/product/myupi.html" target="_blank" rel="noopener noreferrer">NPCI MyUPI help ↗</a></details></Card>
        <Card><details><summary>Report suspected fraud</summary><p>Contact your bank using its official channels. In India, you can report financial cyber fraud through 1930 or the National Cyber Crime Reporting Portal. Keep your payment reference.</p>
          <a href="https://cybercrime.gov.in/" target="_blank" rel="noopener noreferrer">National Cyber Crime Reporting Portal ↗</a></details></Card>
      </div>
    </section>
  </div>;
}
