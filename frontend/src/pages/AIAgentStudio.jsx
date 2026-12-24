import { useState } from 'react';
import { useLocation } from 'react-router-dom';
import AICodeAgent from '../components/AICodeAgent';

export default function AIAgentStudio() {
  const location = useLocation();

  const incoming =
    location.pathname === '/ai-agent' &&
    typeof location.state?.repoUrl === 'string'
      ? location.state.repoUrl.trim()
      : '';

  const [repoUrl, setRepoUrl] = useState(incoming);

  if (incoming && incoming !== repoUrl) {
    setRepoUrl(incoming);
  }

  return (
    <main className="h-[calc(100dvh-100px)] min-h-0 w-full overflow-hidden bg-[#1e1e1e]">
      <AICodeAgent initialRepoUrl={repoUrl} />
    </main>
  );
}