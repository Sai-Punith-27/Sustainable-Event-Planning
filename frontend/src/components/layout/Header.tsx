import React from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import {
  Leaf,
  Calendar,
  Sparkles,
  Tag,
  Shield,
  LogOut,
  LogIn,
  FileText,
  Award,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';

export const Header: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, role, isAuthenticated, logout, isAdmin, isFaculty } = useAuth();

  const handleLogout = async () => {
    await logout();
    navigate('/login');
  };

  const getRoleBadge = (roleStr: string) => {
    switch (roleStr) {
      case 'COLLEGE_ADMIN':
        return (
          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-purple-100 text-purple-800 border border-purple-200">
            Admin
          </span>
        );
      case 'FACULTY':
        return (
          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-blue-100 text-blue-800 border border-blue-200">
            Faculty
          </span>
        );
      case 'STUDENT_ORGANIZER':
        return (
          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-800 border border-emerald-200">
            Organizer
          </span>
        );
      default:
        return (
          <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-slate-100 text-slate-700">
            {roleStr}
          </span>
        );
    }
  };

  return (
    <header className="bg-white border-b border-slate-200 sticky top-0 z-30 shadow-sm">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex justify-between items-center h-16">
          {/* Logo & Brand */}
          <Link to="/" className="flex items-center space-x-3 group">
            <div className="w-10 h-10 rounded-xl bg-gradient-to-tr from-emerald-600 to-green-500 flex items-center justify-center text-white shadow-md shadow-emerald-500/20 group-hover:scale-105 transition-transform">
              <Leaf className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center space-x-2">
                <span className="font-extrabold text-slate-900 tracking-tight text-lg">EcoPlan</span>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">
                  SUSTAINABLE
                </span>
              </div>
              <p className="text-xs text-slate-500 hidden sm:block">AI-Based Sustainable Event Planning Assistant</p>
            </div>
          </Link>

          {/* Navigation Links */}
          <nav className="flex items-center space-x-2 sm:space-x-3">
            <Link
              to="/events/new"
              className={`inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg text-sm font-semibold transition-colors ${
                location.pathname.startsWith('/events/new')
                  ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
              }`}
            >
              <Sparkles className="w-4 h-4 text-emerald-600" />
              <span>Plan Event</span>
            </Link>

            <Link
              to="/events"
              className={`inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg text-sm font-medium transition-colors ${
                location.pathname === '/events'
                  ? 'bg-slate-100 text-slate-900'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
              }`}
            >
              <Calendar className="w-4 h-4" />
              <span>Events</span>
            </Link>

            <Link
              to="/saved-plans"
              className={`inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg text-sm font-medium transition-colors ${
                location.pathname === '/saved-plans' || location.pathname === '/dashboard'
                  ? 'bg-emerald-50 text-emerald-800 border border-emerald-200 font-semibold'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
              }`}
            >
              <FileText className="w-4 h-4 text-emerald-600" />
              <span>Saved Plans</span>
            </Link>

            <Link
              to="/pricing-assumptions"
              className={`inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg text-sm font-medium transition-colors ${
                location.pathname === '/pricing-assumptions'
                  ? 'bg-slate-100 text-slate-900'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
              }`}
            >
              <Tag className="w-4 h-4" />
              <span className="hidden md:inline">Pricing & Benchmarks</span>
              <span className="md:hidden">Pricing</span>
            </Link>

            {/* Faculty Review Link */}
            {(isFaculty || isAdmin) && (
              <Link
                to="/reviews"
                className={`inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg text-sm font-medium transition-colors ${
                  location.pathname === '/reviews'
                    ? 'bg-blue-50 text-blue-800 border border-blue-200 font-semibold'
                    : 'text-blue-700 hover:text-blue-900 hover:bg-blue-50'
                }`}
              >
                <Award className="w-4 h-4 text-blue-600" />
                <span>Reviews</span>
              </Link>
            )}

            {/* Institution Governance Link for Admin / Faculty */}
            {(isAdmin || isFaculty) && (
              <Link
                to="/admin"
                className={`inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg text-sm font-medium transition-colors ${
                  location.pathname === '/admin'
                    ? 'bg-purple-50 text-purple-800 border border-purple-200 font-semibold'
                    : 'text-purple-700 hover:text-purple-900 hover:bg-purple-50'
                }`}
              >
                <Shield className="w-4 h-4 text-purple-600" />
                <span>Governance</span>
              </Link>
            )}

            {/* Auth status & actions */}
            <div className="pl-2 border-l border-slate-200 flex items-center space-x-2">
              {isAuthenticated ? (
                <div className="flex items-center space-x-2">
                  <div className="hidden sm:flex flex-col items-end">
                    <span className="text-xs font-semibold text-slate-800 truncate max-w-[140px]">
                      {user?.full_name || user?.email}
                    </span>
                    {role && getRoleBadge(role)}
                  </div>
                  <button
                    type="button"
                    onClick={handleLogout}
                    className="p-1.5 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-lg transition-colors"
                    title="Sign Out"
                  >
                    <LogOut className="w-4 h-4" />
                  </button>
                </div>
              ) : (
                <Link
                  to="/login"
                  className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg text-sm font-medium text-emerald-700 hover:text-emerald-800 hover:bg-emerald-50 transition-colors"
                >
                  <LogIn className="w-4 h-4" />
                  <span>Sign In</span>
                </Link>
              )}
            </div>
          </nav>
        </div>
      </div>
    </header>
  );
};
