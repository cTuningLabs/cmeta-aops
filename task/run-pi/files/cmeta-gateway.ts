// Licensed under the Apache License, Version 2.0.
// Authors: Grigori Fursin.
//
// The providers of a cMeta AI gateway for ONE run of Pi (task run-pi): an extension Pi loads with "-e <this file>",
// so that nothing is written into Pi's own folder (~/.pi/agent/models.json stays the user's).
//
// What to register comes from the environment of the run:
//
//   CMETA_PI_PROVIDERS   a JSON list [{"id": <provider name>, "config": {name, baseUrl, api, apiKey, headers, models}}]
//                        written by run-pi - addresses, the wire, the model ids and, for a key or a header's value, the
//                        NAME of the variable that holds it ("$CMETA_AI_GATEWAY_KEY", or the bare name for a Pi older
//                        than 0.77.0: Pi reads the variable itself). Never a value.
//
// Without the variable the extension registers nothing.

export default function (pi) {
  const raw = process.env.CMETA_PI_PROVIDERS;
  if (!raw) {
    return;
  }

  let providers;
  try {
    providers = JSON.parse(raw);
  } catch (e) {
    throw new Error("cMeta run-pi: CMETA_PI_PROVIDERS is not JSON (" + e + ")");
  }
  if (!Array.isArray(providers)) {
    throw new Error("cMeta run-pi: CMETA_PI_PROVIDERS is not a list");
  }

  for (const p of providers) {
    if (!p || typeof p.id !== "string" || !p.config || typeof p.config !== "object") {
      throw new Error("cMeta run-pi: a provider of CMETA_PI_PROVIDERS has no id or no config");
    }
    pi.registerProvider(p.id, p.config);
  }
}
