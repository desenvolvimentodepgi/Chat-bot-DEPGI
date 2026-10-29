import React, { useState, useEffect } from 'react';
import { AuthProvider, useAuth } from './context/AuthContext';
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

  if (!isAuthenticated) {
    return <LoginScreen />;
  }

  if (currentTab === 'chat') {
    return <ChatScreen onNavigateCuration={() => setCurrentTab('curation')} />;
  }

  return <CurationScreen onNavigateChat={() => setCurrentTab('chat')} />;
};

export const App: React.FC = () => {
  return (
    <AuthProvider>
      <MainApp />
    </AuthProvider>
  );
};

export default App;
