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
    <div className="h-[calc(100vh-4rem)] w-full overflow-hidden">
      <AICodeAgent initialRepoUrl={repoUrl} />
    </div>
  );
}
