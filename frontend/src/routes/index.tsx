import React from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';
import { MainLayout } from '../components/layout/MainLayout';
import { ProtectedRoute } from '../components/auth/ProtectedRoute';
import { HomePage } from '../pages/HomePage';
import { EventsListPage } from '../pages/EventsListPage';
import { EventCreationPage } from '../pages/EventCreationPage';
import { BudgetPage } from '../pages/BudgetPage';
import { ConstraintsPage } from '../pages/ConstraintsPage';
import { FoodPlanningPage } from '../pages/FoodPlanningPage';
import { WastePlanningPage } from '../pages/WastePlanningPage';
import { PlansPage } from '../pages/PlansPage';
import { PlanComparisonPage } from '../pages/PlanComparisonPage';
import { CompletePlanPage } from '../pages/CompletePlanPage';
import { PricingAssumptionsPage } from '../pages/PricingAssumptionsPage';
import { LoginPage } from '../pages/LoginPage';
import { InvitationAcceptPage } from '../pages/InvitationAcceptPage';
import { GovernancePage } from '../pages/GovernancePage';
import { SavedPlansPage } from '../pages/SavedPlansPage';
import { FacultyReviewPage } from '../pages/FacultyReviewPage';
import { NotFoundPage } from '../pages/NotFoundPage';

export const AppRoutes: React.FC = () => {
  return (
    <Routes>
      <Route element={<MainLayout />}>
        {/* Landing / Dashboard */}
        <Route path="/" element={<HomePage />} />
        <Route
          path="/events"
          element={
            <ProtectedRoute>
              <EventsListPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/saved-plans"
          element={
            <ProtectedRoute>
              <SavedPlansPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/dashboard"
          element={
            <ProtectedRoute>
              <SavedPlansPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/pricing-assumptions"
          element={
            <ProtectedRoute allowedRoles={['COLLEGE_ADMIN', 'STUDENT_ORGANIZER', 'FACULTY']}>
              <PricingAssumptionsPage />
            </ProtectedRoute>
          }
        />

        {/* Authentication & Onboarding Routes (Public) */}
        <Route path="/login" element={<LoginPage />} />
        <Route path="/invitations/accept" element={<InvitationAcceptPage />} />

        {/* Guided Wizard Routes */}
        <Route
          path="/events/new"
          element={
            <ProtectedRoute allowedRoles={['STUDENT_ORGANIZER', 'COLLEGE_ADMIN']}>
              <EventCreationPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/events/:eventId/edit"
          element={
            <ProtectedRoute>
              <EventCreationPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/events/:eventId/budget"
          element={
            <ProtectedRoute>
              <BudgetPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/events/:eventId/constraints"
          element={
            <ProtectedRoute>
              <ConstraintsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/events/:eventId/food"
          element={
            <ProtectedRoute>
              <FoodPlanningPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/events/:eventId/waste"
          element={
            <ProtectedRoute>
              <WastePlanningPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/events/:eventId/plans"
          element={
            <ProtectedRoute>
              <PlansPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/events/:eventId/compare"
          element={
            <ProtectedRoute>
              <PlanComparisonPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/events/:eventId/complete-plan"
          element={
            <ProtectedRoute>
              <CompletePlanPage />
            </ProtectedRoute>
          }
        />

        {/* Faculty Review Portal (Protected - Faculty & Admin) */}
        <Route
          path="/reviews"
          element={
            <ProtectedRoute allowedRoles={['FACULTY', 'COLLEGE_ADMIN']}>
              <FacultyReviewPage />
            </ProtectedRoute>
          }
        />

        {/* Institutional Governance (Protected - Admin & Faculty) */}
        <Route
          path="/admin"
          element={
            <ProtectedRoute allowedRoles={['COLLEGE_ADMIN', 'FACULTY']}>
              <GovernancePage />
            </ProtectedRoute>
          }
        />

        {/* Fallback */}
        <Route path="/404" element={<NotFoundPage />} />
        <Route path="*" element={<Navigate to="/404" replace />} />
      </Route>
    </Routes>
  );
};
