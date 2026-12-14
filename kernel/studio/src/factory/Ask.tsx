// Ask the team: conversations with the factory's lead, a team or a standing agent about the
// project and past work. Each reply is a real run (linked); real changes go through New work.

import { Link, useParams, useSearchParams } from "react-router-dom";
import { MessageSquarePlus, MessagesSquare } from "lucide-react";
import { Button } from "../ds";
import { ThreadList } from "./parts/ask-threads";
import { ConversationView, NewConversation } from "./parts/ask-conversation";

export default function Ask() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const isNew = id === "new";
  return (
    <div className="flex h-full min-h-0">
      <aside className="flex w-[320px] shrink-0 flex-col border-r border-rule bg-surface" aria-label="Conversations">
        <div className="px-5 pb-3 pt-6">
          <div className="flex items-center gap-2">
            <h1 className="min-w-0 flex-1 text-[19px] font-[650] tracking-[-0.01em] text-ink">Ask the team</h1>
            <Link to="/ask/new"><Button size="sm" icon={<MessageSquarePlus size={14} />}>New</Button></Link>
          </div>
          <p className="mt-1.5 text-[12.5px] leading-relaxed text-ink-2">
            Questions about the project or past work. Each reply is a real run. To change code, use <Link to="/work/new" className="text-brand-ink hover:underline">New work</Link>.
          </p>
        </div>
        <ThreadList activeId={isNew ? undefined : id} />
      </aside>
      <section className="min-w-0 flex-1 bg-page">
        {isNew ? <NewConversation initialWho={params.get("who")} />
          : id ? <ConversationView key={id} id={id} />
            : <Welcome />}
      </section>
    </div>
  );
}

function Welcome() {
  return (
    <div className="flex h-full items-center justify-center p-10">
      <div className="max-w-[460px] text-center">
        <MessagesSquare size={28} className="mx-auto mb-3 text-ink-3" />
        <h2 className="text-[17px] font-[650] text-ink">Ask before you build</h2>
        <p className="mt-2 text-[13.5px] text-ink-2">
          The factory's lead knows the code, the rules and every past run. Ask how something works, why a run made a choice,
          or what to do next. It answers; it does not change anything.
        </p>
        <Link to="/ask/new"><Button variant="primary" className="mt-5" icon={<MessageSquarePlus size={15} />}>Start a conversation</Button></Link>
      </div>
    </div>
  );
}
