import React, { useState, useEffect } from 'react';
import { useSearchParams, useNavigate, Link } from 'react-router-dom';
import { governanceApi } from '../api/governance';
import { useAuth } from '../context/AuthContext';
import { InvitationVerifyResponse } from '../types/governance';
import {
  ShieldCheck,
  Building2,
  Mail,
  User,
  Lock,
  Eye,
  EyeOff,
  AlertCircle,
  ArrowRight,
  Loader2,
  Sparkles,
} from 'lucide-react';

export const InvitationAcceptPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { refreshProfile } = useAuth();

  const tokenFromUrl = searchParams.get('token') || '';
  const [token, setToken] = useState<string>(tokenFromUrl);
  const [isVerifying, setIsVerifying] = useState<boolean>(!!tokenFromUrl);
  const [verificationData, setVerificationData] = useState<InvitationVerifyResponse | null>(null);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  // Acceptance form state
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  // Automatically verify when token is present
  useEffect(() => {
    if (!tokenFromUrl) return;

    let isMounted = true;
    const verify = async () => {
      setIsVerifying(true);
      setVerifyError(null);
      try {
        const res = await governanceApi.verifyInvitation(tokenFromUrl);
        if (isMounted) {
          setVerificationData(res);
        }
      } catch (err: any) {
        if (isMounted) {
          setVerifyError(
            err?.message ||
              'Invalid or expired invitation token. Please request a new invitation from your college administrator.'
          );
        }
      } finally {
        if (isMounted) {
          setIsVerifying(false);
        }
      }
    };

    verify();

    return () => {
      isMounted = false;
    };
  }, [tokenFromUrl]);

  const handleManualVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token.trim()) {
      setVerifyError('Please enter an invitation token.');
      return;
    }

    setIsVerifying(true);
    setVerifyError(null);
    try {
      const res = await governanceApi.verifyInvitation(token.trim());
      setVerificationData(res);
    } catch (err: any) {
      setVerifyError(
        err?.message ||
          'Invalid or expired invitation token. Please check the token or contact your administrator.'
      );
    } finally {
      setIsVerifying(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitError(null);

    if (!fullName.trim()) {
      setSubmitError('Please enter your full name.');
      return;
    }

    if (password.length < 12) {
      setSubmitError('Password must be at least 12 characters long.');
      return;
    }

    if (password !== confirmPassword) {
      setSubmitError('Passwords do not match.');
      return;
    }

    try {
      setIsSubmitting(true);
      const activeToken = tokenFromUrl || token.trim();
      await governanceApi.acceptInvitation({
        token: activeToken,
        full_name: fullName.trim(),
        password,
      });

      // Update session profile in AuthContext
      await refreshProfile();
      navigate('/events', { replace: true });
    } catch (err: any) {
      setSubmitError(
        err?.message ||
          'Failed to accept invitation. The invitation may have expired or password does not meet security requirements.'
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const formatRole = (roleStr: string) => {
    switch (roleStr) {
      case 'COLLEGE_ADMIN':
        return 'College Administrator';
      case 'FACULTY':
        return 'Faculty Member';
      case 'STUDENT_ORGANIZER':
        return 'Student Organizer';
      default:
        return roleStr;
    }
  };

  return (
    <div className="min-h-[80vh] flex flex-col justify-center py-12 sm:px-6 lg:px-8">
      <div className="sm:mx-auto sm:w-full sm:max-w-lg">
        <div className="flex justify-center">
          <div className="w-12 h-12 rounded-2xl bg-gradient-to-tr from-emerald-600 to-green-500 flex items-center justify-center text-white shadow-lg shadow-emerald-500/25">
            <Sparkles className="w-6 h-6" />
          </div>
        </div>
        <h2 className="mt-4 text-center text-3xl font-extrabold text-slate-900 tracking-tight">
          Join Your Institution on EcoPlan
        </h2>
        <p className="mt-2 text-center text-sm text-slate-600">
          Accept your invitation to start planning sustainable campus events.
        </p>
      </div>

      <div className="mt-8 sm:mx-auto sm:w-full sm:max-w-lg">
        <div className="bg-white py-8 px-6 shadow-sm border border-slate-200 sm:rounded-2xl sm:px-10">
          {/* Token verification loading */}
          {isVerifying && (
            <div className="py-12 flex flex-col items-center justify-center text-slate-500">
              <Loader2 className="w-8 h-8 animate-spin text-emerald-600 mb-3" />
              <p className="text-sm font-medium">Verifying invitation token...</p>
            </div>
          )}

          {/* Verification error banner */}
          {!isVerifying && verifyError && (
            <div className="mb-6 rounded-xl bg-red-50 border border-red-200 p-4 text-red-800">
              <div className="flex items-start space-x-3">
                <AlertCircle className="w-5 h-5 text-red-600 flex-shrink-0 mt-0.5" />
                <div className="text-sm font-medium">{verifyError}</div>
              </div>
            </div>
          )}

          {/* Prompt for manual token entry if none in URL or verification failed */}
          {!isVerifying && !verificationData && (
            <form onSubmit={handleManualVerify} className="space-y-4" noValidate>
              <div>
                <label className="block text-sm font-semibold text-slate-700">
                  Invitation Token
                </label>
                <p className="text-xs text-slate-500 mb-2">
                  Paste the invitation token provided by your institution administrator.
                </p>
                <input
                  type="text"
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                  placeholder="Paste 64-character token"
                  className="block w-full px-3 py-2.5 border border-slate-300 rounded-xl leading-5 bg-white placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500 text-sm font-mono"
                  required
                />
              </div>

              <button
                type="submit"
                className="w-full flex justify-center items-center py-2.5 px-4 border border-transparent rounded-xl shadow-sm text-sm font-semibold text-white bg-emerald-600 hover:bg-emerald-700"
              >
                <span>Verify Token</span>
                <ArrowRight className="w-4 h-4 ml-2" />
              </button>

              <div className="text-center pt-3">
                <Link
                  to="/login"
                  className="text-xs text-emerald-600 hover:text-emerald-700 font-medium"
                >
                  Already registered? Sign in here
                </Link>
              </div>
            </form>
          )}

          {/* Verified invitation card and account creation form */}
          {!isVerifying && verificationData && (
            <div className="space-y-6">
              <div className="bg-emerald-50/70 border border-emerald-200 rounded-xl p-4 text-emerald-950">
                <div className="flex items-center space-x-2 text-emerald-700 font-bold text-xs uppercase tracking-wider mb-2">
                  <ShieldCheck className="w-4 h-4 text-emerald-600" />
                  <span>Verified Invitation</span>
                </div>
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div>
                    <span className="text-slate-500 block">Institution:</span>
                    <span className="font-semibold text-slate-900 flex items-center mt-0.5">
                      <Building2 className="w-3.5 h-3.5 mr-1 text-slate-500" />
                      {verificationData.institution_name}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-500 block">Assigned Role:</span>
                    <span className="inline-block px-2 py-0.5 rounded-full font-bold bg-white text-emerald-800 border border-emerald-300 mt-0.5">
                      {formatRole(verificationData.role)}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-500 block">Invited Email:</span>
                    <span className="font-medium text-slate-800 flex items-center mt-0.5">
                      <Mail className="w-3.5 h-3.5 mr-1 text-slate-500" />
                      {verificationData.email}
                    </span>
                  </div>
                  {verificationData.department && (
                    <div>
                      <span className="text-slate-500 block">Department:</span>
                      <span className="font-medium text-slate-800 mt-0.5">
                        {verificationData.department}
                      </span>
                    </div>
                  )}
                </div>
              </div>

              {submitError && (
                <div className="rounded-xl bg-red-50 border border-red-200 p-4 flex items-start space-x-3 text-red-800">
                  <AlertCircle className="w-5 h-5 text-red-600 flex-shrink-0 mt-0.5" />
                  <div className="text-sm font-medium">{submitError}</div>
                </div>
              )}

              <form onSubmit={handleSubmit} className="space-y-4" noValidate>
                <div>
                  <label className="block text-sm font-semibold text-slate-700">
                    Your Full Name
                  </label>
                  <div className="mt-1 relative rounded-xl shadow-sm">
                    <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                      <User className="w-4 h-4" />
                    </div>
                    <input
                      type="text"
                      required
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="e.g. Dr. Jane Smith or Alex Johnson"
                      className="block w-full pl-10 pr-3 py-2.5 border border-slate-300 rounded-xl leading-5 bg-white placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500 text-sm"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-sm font-semibold text-slate-700">
                    Create Password
                  </label>
                  <div className="mt-1 relative rounded-xl shadow-sm">
                    <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                      <Lock className="w-4 h-4" />
                    </div>
                    <input
                      type={showPassword ? 'text' : 'password'}
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Minimum 12 characters"
                      className="block w-full pl-10 pr-10 py-2.5 border border-slate-300 rounded-xl leading-5 bg-white placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500 text-sm"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword(!showPassword)}
                      className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-600"
                    >
                      {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    Must be at least 12 characters long. Passphrases are highly encouraged.
                  </p>
                </div>

                <div>
                  <label className="block text-sm font-semibold text-slate-700">
                    Confirm Password
                  </label>
                  <div className="mt-1 relative rounded-xl shadow-sm">
                    <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                      <Lock className="w-4 h-4" />
                    </div>
                    <input
                      type={showPassword ? 'text' : 'password'}
                      required
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      placeholder="Re-enter your password"
                      className="block w-full pl-10 pr-3 py-2.5 border border-slate-300 rounded-xl leading-5 bg-white placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500 text-sm"
                    />
                  </div>
                </div>

                <div className="pt-2">
                  <button
                    type="submit"
                    disabled={isSubmitting}
                    className="w-full flex justify-center items-center py-2.5 px-4 border border-transparent rounded-xl shadow-sm text-sm font-semibold text-white bg-emerald-600 hover:bg-emerald-700 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-emerald-500 disabled:opacity-50 transition-colors"
                  >
                    {isSubmitting ? (
                      <>
                        <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                        <span>Creating Account...</span>
                      </>
                    ) : (
                      <>
                        <span>Accept & Register</span>
                        <ArrowRight className="w-4 h-4 ml-2" />
                      </>
                    )}
                  </button>
                </div>
              </form>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
