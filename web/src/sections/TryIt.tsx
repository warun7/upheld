import { useEffect, useRef, useState } from "react";
import { Section } from "../components/ui";

const SPACE = "https://warun7-upheld.hf.space";
const SPACE_PAGE = "https://huggingface.co/spaces/warun7/upheld";

export function TryIt() {
  const frame = useRef<HTMLIFrameElement>(null);
  const [src, setSrc] = useState<string>();

  // The Space runs iframe-resizer's other half, so the frame grows when the report appears.
  useEffect(() => {
    if (src) void import("iframe-resizer").then(({ iframeResizer }) => iframeResizer({ checkOrigin: [SPACE] }, frame.current!));
  }, [src]);

  const open = () => setSrc(`${SPACE}/?__theme=${document.documentElement.dataset.theme === "dark" ? "dark" : "light"}`);

  return (
    <Section id="try">
      <div className="px-5 py-16 sm:px-8 md:py-20 lg:px-12">
        <h2 className="display text-4xl leading-[1.02] md:text-[3.25rem]">Try it on your own answer</h2>
        <p className="mt-5 max-w-[56ch] text-lg leading-relaxed text-ink-2">
          The demo runs on Hugging Face's servers, on a free GPU. You get about three full checks here, and more if you{" "}
          <a className="text-ink underline decoration-line-strong underline-offset-4 hover:decoration-accent" href={SPACE_PAGE}>
            open it on Hugging Face
          </a>{" "}
          signed in. To keep an answer on your own machine,{" "}
          <a className="text-ink underline decoration-line-strong underline-offset-4 hover:decoration-accent" href="#install">
            run upheld locally
          </a>
          .
        </p>
        {!src && (
          <button type="button" className="btn btn-primary mt-8" onClick={open}>
            Load the demo
          </button>
        )}
      </div>
      {src && <iframe ref={frame} src={src} title="upheld demo" className="block w-full border-t border-line" style={{ height: 800 }} />}
    </Section>
  );
}
