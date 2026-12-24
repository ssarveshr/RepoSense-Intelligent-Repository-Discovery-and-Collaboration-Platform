import { useState } from 'react';
import { useLocation } from 'react-router-dom';
import AICodeAgent from '../components/AICodeAgent';

export default function AIAgentStudio() {
  const location = useLocation();
  const incoming =
    location.pathname === '/ai-agent' && typeof location.state?.repoUrl === 'string'
      ? location.state.repoUrl.trim()
      : '';
  const [repoUrl, setRepoUrl] = useState(incoming);

  if (incoming && incoming !== repoUrl) {
    setRepoUrl(incoming);
  }

  return (
    <main className="fixed inset-0 z-0 box-border overflow-hidden bg-[#202124] pt-[96px]">
      <div className="h-full min-h-0 w-full overflow-hidden">
        <AICodeAgent initialRepoUrl={repoUrl} />
      </div>
    </main>
  );
}
