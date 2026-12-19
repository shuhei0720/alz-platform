import { Route, Routes } from "react-router";
import { useSession } from "./api";
import { Shell } from "./components/Shell";
import { ErrorState, Loading } from "./components/States";
import { AddressesPage } from "./pages/Addresses";
import { Admin } from "./pages/Admin";
import { AdminRecommendations } from "./pages/AdminRecommendations";
import { AgentsPage, ConversationPage, InvestigatePage } from "./pages/Agents";
import { AllocationPage } from "./pages/Allocation";
import { Diagram } from "./pages/Diagram";
import { Docs } from "./pages/Docs";
import { Home } from "./pages/Home";
import { LedgerPage } from "./pages/Ledger";
import { NotFound } from "./pages/NotFound";
import { RequestDetail } from "./pages/RequestDetail";
import { RequestNew } from "./pages/RequestNew";
import { Requests } from "./pages/Requests";
import { SubscriptionPage } from "./pages/Subscription";
import { TeamPage, TeamsPage } from "./pages/Teams";

export function App() {
  const session = useSession();

  if (session.isPending) {
    return (
      <div className="site">
        <div className="columns">
          <Loading label="ポータルを読み込んでいます" />
        </div>
      </div>
    );
  }
  if (session.isError) {
    return (
      <div className="site">
        <div className="columns">
          <ErrorState error={session.error} onRetry={() => session.refetch()} />
        </div>
      </div>
    );
  }

  return (
    <Shell session={session.data}>
      <Routes>
        <Route path="/" element={<Home session={session.data} />} />
        <Route path="/diagram" element={<Diagram session={session.data} />} />
        <Route path="/subscriptions/:id" element={<SubscriptionPage session={session.data} />} />
        <Route path="/ledger" element={<LedgerPage session={session.data} />} />
        <Route path="/ledger/dns" element={<LedgerPage session={session.data} view="dns" />} />
        <Route
          path="/ledger/firewall"
          element={<LedgerPage session={session.data} view="firewall" />}
        />
        <Route
          path="/ledger/exemptions"
          element={<LedgerPage session={session.data} view="exemptions" />}
        />
        <Route
          path="/ledger/access"
          element={<LedgerPage session={session.data} view="access" />}
        />
        <Route path="/costs" element={<AllocationPage session={session.data} />} />
        <Route path="/addresses" element={<AddressesPage session={session.data} />} />
        <Route path="/teams" element={<TeamsPage />} />
        <Route path="/teams/:name" element={<TeamPage />} />
        <Route path="/requests" element={<Requests session={session.data} />} />
        <Route path="/requests/new" element={<RequestNew session={session.data} />} />
        <Route path="/requests/new/:kind" element={<RequestNew session={session.data} />} />
        <Route path="/requests/:id" element={<RequestDetail session={session.data} />} />
        <Route path="/consult" element={<AgentsPage session={session.data} />} />
        <Route path="/consult/:id" element={<ConversationPage />} />
        <Route path="/docs" element={<Docs session={session.data} />} />
        <Route path="/docs/:id" element={<Docs session={session.data} />} />
        <Route path="/admin" element={<Admin session={session.data} />} />
        <Route
          path="/admin/recommendations"
          element={<AdminRecommendations session={session.data} />}
        />
        <Route path="/admin/investigate" element={<InvestigatePage session={session.data} />} />
        <Route path="/admin/investigate/:id" element={<ConversationPage />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Shell>
  );
}
