import { useLocation } from 'react-router-dom';
import AICodeAgent from '../components/AICodeAgent';

export default function AIAgentStudio() {
  const location = useLocation();
  const repoUrl = location.state?.repoUrl || '';

  return (
    <div className="h-[calc(100vh-4rem)] w-full overflow-hidden">
      <AICodeAgent initialRepoUrl={repoUrl} />
    </div>
  );
}
