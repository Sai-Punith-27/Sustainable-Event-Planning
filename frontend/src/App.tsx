import React from 'react';
import { BrowserRouter } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import { PlanningWizardProvider } from './context/PlanningWizardContext';
import { AppRoutes } from './routes';

export const App: React.FC = () => {
  return (
    <BrowserRouter>
      <AuthProvider>
        <PlanningWizardProvider>
          <AppRoutes />
        </PlanningWizardProvider>
      </AuthProvider>
    </BrowserRouter>
  );
};

export default App;
