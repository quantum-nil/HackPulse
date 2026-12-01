document.addEventListener("DOMContentLoaded", () => {
  const tabSignup = document.getElementById("tab-signup");
  const tabLogin = document.getElementById("tab-login");
  const nameWrap = document.getElementById("field-name-wrap");
  const nameInput = document.getElementById("auth-name");
  const emailInput = document.getElementById("auth-email");
  const passInput = document.getElementById("auth-password");
  const titleEl = document.getElementById("auth-form-title");
  const subEl = document.getElementById("auth-form-sub");
  const submitBtn = document.getElementById("auth-submit-btn");
  const alertEl = document.getElementById("auth-alert");
  const form = document.getElementById("auth-form");
  const togglePassBtn = document.getElementById("toggle-password");

  togglePassBtn?.addEventListener("click", () => {
    const isHidden = passInput.type === "password";
    passInput.type = isHidden ? "text" : "password";
    togglePassBtn.textContent = isHidden ? "Hide" : "Show";
    togglePassBtn.setAttribute("aria-label", isHidden ? "Hide password" : "Show password");
    togglePassBtn.setAttribute("aria-pressed", String(isHidden));
  });

  // Default to Login if user has previously signed in on this browser; otherwise Sign Up
  let mode = localStorage.getItem("hp_has_signed_in") === "1" ? "login" : "signup";

  const showAlert = (msg) => {
    alertEl.textContent = msg;
    alertEl.classList.remove("hidden");
  };

  const clearAlert = () => {
    alertEl.textContent = "";
    alertEl.classList.add("hidden");
  };

  const setMode = (nextMode) => {
    mode = nextMode;
    clearAlert();
    const isSignup = mode === "signup";
    tabSignup.classList.toggle("active", isSignup);
    tabSignup.setAttribute("aria-selected", String(isSignup));
    tabLogin.classList.toggle("active", !isSignup);
    tabLogin.setAttribute("aria-selected", String(!isSignup));

    nameWrap.classList.toggle("hidden", !isSignup);
    nameInput.required = isSignup;
    passInput.autocomplete = isSignup ? "new-password" : "current-password";

    if (isSignup) {
      titleEl.textContent = "Create your HackPulse account";
      subEl.textContent = "Start tracking your hackathons and AI schedules in seconds.";
      submitBtn.textContent = "Create Account & Enter Dashboard";
    } else {
      titleEl.textContent = "Welcome back to HackPulse";
      subEl.textContent = "Log in to view your live hackathon timers and AI plans.";
      submitBtn.textContent = "Log In to Dashboard";
    }
  };

  tabSignup.addEventListener("click", () => setMode("signup"));
  tabLogin.addEventListener("click", () => setMode("login"));
  setMode(mode);

  // Check URL error params (e.g. from Google SSO)
  const params = new URLSearchParams(window.location.search);
  const err = params.get("error");
  if (err === "google_not_configured") {
    showAlert(
      "Google SSO requires GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in your .env (or Render environment variables). You can sign up or log in with email below right now."
    );
  } else if (err) {
    showAlert("Google sign-in could not be completed. Please try again or use email & password.");
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAlert();
    submitBtn.disabled = true;

    const endpoint = mode === "signup" ? "/api/auth/signup" : "/api/auth/login";
    const payload =
      mode === "signup"
        ? {
            name: nameInput.value.trim(),
            email: emailInput.value.trim(),
            password: passInput.value,
          }
        : {
            email: emailInput.value.trim(),
            password: passInput.value,
          };

    try {
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showAlert(data.detail || "Authentication failed. Please check your details.");
        return;
      }
      localStorage.setItem("hp_has_signed_in", "1");
      window.location.href = "/";
    } catch {
      showAlert("Network error connecting to HackPulse server.");
    } finally {
      submitBtn.disabled = false;
    }
  });
});
