import React, { useState, useEffect } from 'react';
import { AuthProvider, useAuth } from './context/AuthContext';
import { AmbientGlow } from './components/AmbientGlow';
import { Navbar } from './components/Navbar';
import { LoginScreen } from './pages/LoginScreen';
import { ChatScreen } from './pages/ChatScreen';
import { CurationScreen } from './pages/CurationScreen';

const MainApp: React.FC = () => {
  const { isAuthenticated, isAdmin } = useAuth();
  const [currentTab, setCurrentTab] = useState<'chat' | 'curation'>('chat');

  // Redirecionamento por papel: Se o usuário comum for autenticado, garante que a aba ativa seja chat
  useEffect(() => {
    if (!isAdmin && currentTab === 'curation') {
      setCurrentTab('chat');
    }
  }, [isAdmin, currentTab]);

  return (
    <>
      <AmbientGlow />
      <div className="app-root">
        {!isAuthenticated ? (
          <LoginScreen />
        ) : (
          <>
            <Navbar currentTab={currentTab} onSelectTab={(tab) => setCurrentTab(tab)} />
            {currentTab === 'chat' && <ChatScreen />}
            {currentTab === 'curation' && <CurationScreen />}
          </>
        )}
      </div>
    </>
  );
};

export const App: React.FC = () => {
  return (
    <AuthProvider>
      <MainApp />
    </AuthProvider>
  );
};

export default App;
