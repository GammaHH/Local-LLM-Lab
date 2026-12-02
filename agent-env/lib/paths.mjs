// Node-side reader for agent-env/config/paths.json.
//
// The PowerShell resolver is lib/Paths.ps1; this is the same contract for the
// delegation broker, so no machine path is hardcoded in JavaScript either. A
// path that cannot be resolved comes back as null and its name is listed in
// .unresolved — never guessed.

import { readFileSync, existsSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));

function expand(value) {
  if (typeof value !== 'string' || !value) return value;
  return value.replace(/%([^%]+)%/g, (whole, name) => process.env[name] ?? whole);
}

function firstExisting(candidates) {
  for (const candidate of candidates ?? []) {
    const path = expand(candidate);
    if (path && existsSync(path)) return path;
  }
  return null;
}

export function getObsfPaths(configPath = join(here, '..', 'config', 'paths.json')) {
  if (!existsSync(configPath)) throw new Error('paths_config_not_found: ' + configPath);
  const cfg = JSON.parse(readFileSync(configPath, 'utf8'));
  const unresolved = [];

  const projectRoot = firstExisting(cfg.projectRootCandidates);
  if (!projectRoot) unresolved.push('projectRoot');

  const sf5SourceRoot = firstExisting(cfg.sf5SourceRootCandidates);
  if (!sf5SourceRoot) unresolved.push('sf5SourceRoot');

  const researchRoot = expand(cfg.researchRoot);

  return {
    configPath,
    projectRoot,
    researchRoot,
    sf5SourceRoot,
    sf5PinnedRef: cfg.sf5PinnedRef ?? 'HEAD',
    sf5PathPrefix: cfg.sf5PathPrefix ?? 'core/src/main/java/',
    paperServerRoot: expand(cfg.paperServerRoot),
    brokerStateDir: expand(cfg.brokerStateDir),
    delegationRoot: expand(cfg.delegationRoot),
    delegationLogDir: expand(cfg.delegationLogDir),
    ollamaBaseUrl: cfg.ollamaBaseUrl,
    brokerBaseUrl: cfg.brokerBaseUrl,
    unresolved,
  };
}
