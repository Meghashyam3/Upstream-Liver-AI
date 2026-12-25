import "@fontsource-variable/plus-jakarta-sans";
import "./site.css";
import {
  ArrowUpRight,
  ChevronRight,
  FileUp,
  Scan,
  Layers,
  ClipboardCheck,
  Download,
  ShieldCheck,
} from "lucide-react";
import { Nav, Preview, Logo, Action, Guide } from "./controls";
const demo = "/portal/trial/",
  login = "/portal/sign-in/";
const links = {
  home: "Home",
  why: "Why Upstream",
  workflow: "How it works",
  features: "Features",
  learn: "Learn",
  about: "About",
};
export const titles = {
  why: links.why,
  workflow: links.workflow,
  features: links.features,
  learn: links.learn,
  about: links.about,
  privacy: "Privacy",
  terms: "Terms of use",
};
const steps = [
  [
    "Upload",
    "Choose a de-identified CT volume or a series of DICOM images. Check the preview before starting.",
    FileUp,
  ],
  [
    "Analyze",
    "Two models work together. One outlines the liver. The other marks areas inside it for review.",
    Scan,
  ],
  [
    "Explore",
    "Scroll through cross sections, follow one point across three views or rotate a 3D surface.",
    Layers,
  ],
  [
    "Review",
    "Inspect each marked area against the original image. Correct the outline or dismiss a finding.",
    ClipboardCheck,
  ],
  [
    "Export",
    "Save a revision and download its measurements, outlines and research report.",
    Download,
  ],
];
const capabilities = [
  [
    "Three views, one location",
    "Look at the same point from above, from the front and from the side. Linked crosshairs keep your place.",
  ],
  [
    "A 3D view of the liver",
    "Rotate the surface, adjust transparency and select a marked region to see where it sits inside the liver.",
  ],
  [
    "Measurements with context",
    "Check volume, dimensions and image intensity. Physical measurements depend on the spacing recorded in the scan.",
  ],
  [
    "Corrections you can revisit",
    "Use a brush or eraser, undo changes, add missed regions and compare a finalized revision with the original AI mask.",
  ],
  [
    "Studies over time",
    "Open two studies from the same subject to compare independent slices. The viewer does not automatically match lesions across scans.",
  ],
  [
    "Research exports",
    "Save NIfTI masks, derived DICOM images and segmentations, PDF reports, CSV tables and JSON records. A ZIP bundle keeps a revision with its processing details.",
  ],
];
const faq = [
  [
    "Can I explore without uploading a scan?",
    "Yes. Try demo opens an illustrated example directly in your browser. No account, file or processing wait is required.",
  ],
  [
    "What is a liver lesion?",
    "A lesion is an area of tissue that looks different from its surroundings. A mark in Upstream is a prompt for review. It cannot tell you whether an area is cancer.",
  ],
  [
    "Which files can I use?",
    "The workspace accepts a 3D CT volume in NIfTI format (.nii or .nii.gz) or a DICOM series. Choose the original scan, not a segmentation mask, screenshot or PDF.",
  ],
  [
    "Can I use the results for diagnosis?",
    "No. Upstream is a research tool. AI can miss lesions and flag healthy tissue. Consult a qualified clinician about medical concerns.",
  ],
];
const guide = [
  ...faq,
  [
    "Getting started",
    "Choose Try demo. Scroll through the linked CT views. Select a region to jump to it. Practice decisions stay in that tab. Reset clears them.",
  ],
  [
    "CT scan and slice",
    "A CT scan contains many cross-sectional images called slices. Together they form a volume. Axial, coronal and sagittal describe three directions for looking through that volume.",
  ],
  [
    "Segmentation, mask and overlay",
    "Segmentation means outlining a structure. The mask records which parts belong to it. The overlay draws that mask in color over the scan. Hide the overlay to see the underlying image.",
  ],
  [
    "Uploading a study",
    "Sign in, create or select a coded subject, then choose Upload CT. Remove identifiers before upload. Confirm the series and scan details, then start processing. The upload limit is 768 MiB.",
  ],
  [
    "Using the 3D viewer",
    "Open a processed study and select 3D. Drag to rotate, scroll to zoom and right-drag to pan. Lower liver opacity to see inside. Use Reset camera if you lose your place.",
  ],
  [
    "Reviewing findings",
    "Select a candidate to locate it. Compare with the original CT. Accept or dismiss the mark, or edit the mask. Save corrections before finalizing.",
  ],
  [
    "Exporting results",
    "Open Saved exports in a saved revision. Reviewers can choose a report, measurements or masks. A bundle includes derived CT images, so keep it private.",
  ],
  [
    "Troubleshooting",
    "If an upload fails, check the file type, size and series. For processing errors, open Activity and review the stage before retrying. If 3D is unavailable, use the linked 2D views.",
  ],
];
const pages = {
  why: [
    "Why Upstream",
    "See a finding in context.",
    "A single CT can contain hundreds of slices. Upstream brings the images, AI suggestions and reviewer decisions together so you can trace a mark back to its source.",
    [
      [
        "Find your bearings",
        "Select a possible lesion and open the matching slice. Compare it with adjacent slices and check it from another angle.",
      ],
      [
        "See what the model added",
        "A colored overlay shows exactly where the model drew a boundary. Turn it off to inspect the underlying scan.",
      ],
      [
        "Keep the reviewer in control",
        "An AI suggestion can be wrong. Record a decision, correct a mask and preserve the original prediction for comparison.",
      ],
    ],
  ],
  workflow: [
    "How it works",
    "From a CT scan to a reviewed study.",
    "Follow the five steps in the signed-in workspace. The public demo skips uploading and processing.",
    steps,
  ],
  features: [
    "Features",
    "Look closer at a scan.",
    "Drag the divider to compare a synthetic illustration with its example overlay. Toggle the liver and possible lesion separately.",
    capabilities,
  ],
  learn: [
    "Learn",
    "A guide to your first study.",
    "Start with the demo or search for a term you see in the workspace.",
  ],
  about: [
    "About Upstream",
    "Liver imaging for research.",
    "Upstream helps researchers examine CT images, review AI suggestions and document their corrections.",
    [
      [
        "How the models work",
        "TotalSegmentator 297 estimates the liver boundary on a 3 mm grid. The pretrained TotalSegmentator CT liver lesion model (Dataset 591) examines a crop around the liver. The predicted liver mask limits which regions are shown.",
      ],
      [
        "Where results can fail",
        "Small lesions can be missed. An inaccurate liver boundary can hide a finding, and healthy tissue can be flagged. Optional model scores are uncalibrated and do not measure cancer risk.",
      ],
      [
        "What has been measured",
        "In one local CPU benchmark, a public research scan took about 149 seconds for inference with four threads on an Intel Core i5-13420H. That excludes upload and review. One timing cannot predict other scans or establish diagnostic accuracy.",
      ],
      [
        "What comes next",
        "Research priorities include improving detection of small lesions and measuring false positives on independent scans. No clinical performance claim is made.",
      ],
    ],
  ],
  privacy: [
    "Privacy",
    "How data is handled.",
    "Use only authorized, de-identified research material.",
    [
      [
        "Public pages and demo",
        "The preview uses a generated illustration. The demo displays a saved TCIA research CT and model predictions. Practice decisions stay in memory. No scan upload is needed. The guide can remember your reading theme in this browser.",
      ],
      [
        "Signed-in studies",
        "Uploaded files go to the server running the workspace. It stores study data, image derivatives, masks, notes, reviewer decisions and access records. Keep names out of subject codes and notes. Check images for embedded identifying text before uploading.",
      ],
      [
        "Access and retention",
        "Sign-in uses a session cookie. Sign out on shared devices. Archiving hides records but does not erase them. Permanent deletion and backup retention depend on the operator. Contact your workspace administrator before sharing or deleting research data.",
      ],
      [
        "Downloads",
        "Exported reports and ZIP files may contain images and reviewer notes. Keep copies in approved private storage.",
      ],
    ],
  ],
  terms: [
    "Terms of use",
    "Research use only.",
    "Use Upstream only with data you have permission to process.",
    [
      [
        "Scope",
        "The viewer and segmentation tools support research. Do not use them to diagnose, treat or make clinical decisions.",
      ],
      [
        "Your responsibilities",
        "Remove identifying information, protect your account and follow your institution’s data policies. Verify automated results against the source scan.",
      ],
      [
        "Examples and limitations",
        "Public illustrations are synthetic and do not represent model performance. A missing mark does not rule out a lesion. A highlighted region is not a confirmed diagnosis.",
      ],
    ],
  ],
};
function Start() {
  return (
    <div className="us-actions">
      <Action href={demo}>Try demo</Action>
      <Action secondary href={login}>
        Sign in
      </Action>
    </div>
  );
}
function Hero() {
  return (
    <div className="us-hero us-wrap">
      <div>
        <div className="us-kicker">
          <i />
          Liver CT research platform
        </div>
        <h1>
          Explore liver CT
          <br /> scans in <em>2D and 3D.</em>
        </h1>
        <p>
          See how AI outlines the liver and highlights areas that may need a closer look. Drag the divider to compare the two views.
        </p>
        <Start />
        <small>No account or scan needed for the demo.</small>
      </div>
      <Preview />
    </div>
  );
}
function Listing({ items }) {
  return (
    <div className="us-list">
      {items.map(([h, p, Icon], i) => (
        <section key={h}>
          <span>{Icon ? <Icon /> : String(i + 1).padStart(2, "0")}</span>
          <h2>{h}</h2>
          <p>{p}</p>
        </section>
      ))}
    </div>
  );
}
function Home() {
  return (
    <>
      <Hero />
      <section className="us-strip">
        <div className="us-wrap">
          <div className="us-head">
            <h2>How it works</h2>
            <a href="/portal/workflow/">
              View the walkthrough <ArrowUpRight />
            </a>
          </div>
          <ol>
            {steps.map(([name, body, Icon]) => (
              <li key={name}>
                <Icon />
                <h3>{name}</h3>
                <p>{body}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>
      <section className="us-wrap us-section">
        <div className="us-head">
          <h2>Inside the workspace</h2>
          <a href="/portal/features/">
            All features <ArrowUpRight />
          </a>
        </div>
        <Listing items={capabilities.slice(0, 3)} />
        <p className="us-formats">
          Supported CT formats <b>DICOM series</b>
          <b>NIfTI (.nii, .nii.gz)</b>
        </p>
      </section>
      <section className="us-wrap us-section us-faq">
        <div>
          <h2>Common questions</h2>
          <a href="/portal/learn/">
            Read the guide <ChevronRight />
          </a>
        </div>
        <div>
          {faq.map(([q, a]) => (
            <details key={q}>
              <summary>{q}</summary>
              <p>{a}</p>
            </details>
          ))}
        </div>
      </section>
    </>
  );
}
function Detail({ section }) {
  const [kicker, headline, intro, items] = pages[section];
  return (
    <article className="us-wrap us-article">
      <div className="us-kicker">{kicker}</div>
      <h1>{headline}</h1>
      <p>{intro}</p>
      {section === "features" && <Preview />}
      {section === "learn" ? (
        <Guide items={guide} />
      ) : (
        <Listing items={items} />
      )}
    </article>
  );
}
export default function Site({ section }) {
  return (
    <div className="us-site">
      <a href="#main" className="us-skip">
        Skip to content
      </a>
      <Nav links={links} section={section} />
      <main id="main">
        {section === "home" ? <Home /> : <Detail section={section} />}
        <section className="us-end us-wrap">
          <div>
            <h2>Explore an example study</h2>
            <p>Explore a completed scan and its highlighted regions.</p>
          </div>
          <Start />
        </section>
      </main>
      <footer>
        <div className="us-wrap">
          <Logo />
          <div>
            <a href="/portal/learn/">Guide</a>
            <a href="/portal/about/">About the models</a>
            <a href="/portal/privacy/">Privacy</a>
            <a href="/portal/terms/">Terms of use</a>
          </div>
          <small>
            <ShieldCheck />
            Research only · No clinical decisions
          </small>
        </div>
      </footer>
    </div>
  );
}
