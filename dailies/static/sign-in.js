"use strict";
{
  const $ = (id) => document.getElementById(id);
  const names = {google: "Google", github: "GitHub"};
  const problems = {
    again: "Sign-in did not finish. Try again.",
    refused: "That account cannot sign in here. If you have an invite link, open it and use the account with the invited address.",
  };
  const isInvite = location.pathname === "/invite";
  const invite = isInvite ? location.hash.slice(1) : "";
  const problem = new URLSearchParams(location.search).get("problem");
  // Keep the one-time code out of the address bar and the browser's history.
  history.replaceState(null, "", isInvite ? "/invite" : "/sign-in");

  async function ask(path, body) {
    const reply = await fetch(path, body === undefined
      ? {headers: {"X-Dailies": "1"}, cache: "no-store"}
      : {method: "POST", headers: {"Content-Type": "application/json", "X-Dailies": "1"}, body: JSON.stringify(body)});
    const answer = await reply.json();
    if (reply.ok) return answer;
    throw Object.assign(new Error(answer.error), {status: reply.status});
  }
  function show(title, text, choices) {
    $("title").textContent = title;
    $("text").textContent = text;
    $("choices").replaceChildren(...choices.map(([label, run], index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = index ? "button" : "button main";
      button.textContent = label;
      button.onclick = async () => {
        $("message").textContent = "";
        button.disabled = true;
        try {
          await run();
        } catch (error) {
          $("message").textContent = error.name === "NotAllowedError" ? "The passkey step was canceled. Try again." : error.message;
        }
        button.disabled = false;
      };
      return button;
    }));
    showPage();
  }
  const leave = async () => {
    await ask("/api/sign-out", {});
    location.replace("/sign-in");
  };
  async function choose() {
    const {providers} = await ask("/api/sign-in");
    show(invite ? "You’re invited" : "Sign in",
      invite ? "Use the account that has the address this invite was sent to."
        : isInvite ? "This link is incomplete. Copy the whole link from your invite." : "You need an invite before your first sign-in.",
      isInvite && !invite ? [] : providers.map((name) => [`Continue with ${names[name]}`, async () => {
        location.assign((await ask("/api/sign-in", {provider: name, invite})).address);
      }]));
  }
  async function confirm() {
    const {step, options} = await ask("/api/passkey/ask", {});
    const credential = await navigator.credentials.get({publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(options)});
    await ask("/api/passkey/use", {step, credential: credential.toJSON()});
    location.replace("/now");
  }
  async function enroll() {
    const {step, options} = await ask("/api/passkey/offer", {});
    const credential = await navigator.credentials.create({publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options)});
    await ask("/api/passkey/add", {step, name: "First passkey", credential: credential.toJSON()});
    location.replace("/now");
  }
  async function start() {
    if (problems[problem]) $("message").textContent = problems[problem];
    if (invite || isInvite) return choose();
    let me;
    try {
      me = await ask("/api/session");
    } catch (error) {
      if (error.status === 401) return choose();
      throw error;
    }
    if (me.confirmed) location.replace(me.view_only ? "/promises" : "/now");
    else if (me.passkeys.length) show("Confirm it’s you", `Owners use a passkey. You are signed in as ${me.email}.`, [["Use your passkey", confirm], ["Sign out", leave]]);
    else if (me.can_add_passkey) show("Make a passkey", "Owners confirm each sign-in with a passkey, such as your fingerprint or a security key.", [["Make a passkey", enroll], ["Sign out", leave]]);
    else show("Passkey needed", "You have no passkey, and this sign-in cannot add one. Ask another owner for a new invite, or run dailies-server person invite on the server.", [["Sign out", leave]]);
  }
  start().catch((error) => {
    $("text").textContent = "";
    $("message").textContent = error.status ? error.message : "Can’t reach the server. Check your connection and reload.";
    showPage();
  });
}
