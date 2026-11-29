#!/usr/bin/env node
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const usage = `Usage:
  node scripts/create-worktree.mjs --repo PATH --branch NAME --path PATH --name NAME [--base REF] [--no-focus]

Creates a Git worktree and opens it as a Herdr space. The target path must be
absolute and must not already exist. Existing local branches are checked out;
otherwise a new branch is created from --base (default: HEAD).

Examples:
  node scripts/create-worktree.mjs --repo /absolute/path/to/api --branch fix/login --path /absolute/path/to/worktrees/api/fix-login --name fix-login
  node scripts/create-worktree.mjs --repo /absolute/path/to/api --branch fix/login --path /absolute/path/to/worktrees/api/fix-login --name fix-login --base origin/main --no-focus

Requires Git and a running Herdr window accessible through herdr-app.
`;

function fail(message, code = 2) {
  process.stderr.write(`${message}\n`);
  process.exit(code);
}

function run(command, args, options = {}) {
  const result = spawnSync(command, args, {
    cwd: options.cwd,
    encoding: 'utf8',
    shell: false,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  const context = options.failureContext ? ` ${options.failureContext}` : '';
  if (result.error) fail(`Could not run ${command}: ${result.error.message}.${context}`, 1);
  if (result.signal) fail(`${command} stopped by signal ${result.signal}.${context}`, 1);
  if (result.status !== 0) {
    const detail = (result.stderr || result.stdout || '').trim();
    fail(`${command} exited with status ${result.status}${detail ? `:\n${detail}` : '.'}${context}`, result.status || 1);
  }
  return result.stdout.trim();
}

function hasLocalBranch(repository, ref) {
  const result = spawnSync('git', ['-C', repository, 'show-ref', '--verify', '--quiet', `refs/heads/${ref}`], {
    encoding: 'utf8',
    shell: false,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  if (result.error) fail(`Could not run git: ${result.error.message}`, 1);
  if (result.signal) fail(`git stopped by signal ${result.signal}.`, 1);
  if (result.status === 0) return true;
  if (result.status === 1) return false;
  const detail = (result.stderr || result.stdout || '').trim();
  fail(`git show-ref exited with status ${result.status}${detail ? `:\n${detail}` : '.'}`, result.status || 1);
}

function parseArgs(argv) {
  const values = new Map();
  let noFocus = false;
  for (let index = 0; index < argv.length; index += 1) {
    const token = argv[index];
    if (token === '--help' || token === '-h') {
      process.stdout.write(usage);
      process.exit(0);
    }
    if (token === '--no-focus') {
      if (noFocus) fail('Duplicate flag: --no-focus');
      noFocus = true;
      continue;
    }
    if (!['--repo', '--branch', '--path', '--name', '--base'].includes(token)) {
      fail(`Unknown argument: ${token}\n\n${usage}`);
    }
    if (values.has(token)) fail(`Duplicate argument: ${token}`);
    const value = argv[index + 1];
    if (!value || value.startsWith('--')) fail(`Missing value for ${token}`);
    values.set(token, value);
    index += 1;
  }

  for (const required of ['--repo', '--branch', '--path', '--name']) {
    if (!values.has(required)) fail(`Missing required argument: ${required}\n\n${usage}`);
  }
  return { values, noFocus };
}

function parseJson(output, label) {
  try {
    return JSON.parse(output);
  } catch {
    fail(`${label} did not return valid JSON; no further action was taken.`, 1);
  }
}

const { values, noFocus } = parseArgs(process.argv.slice(2));
const repoInput = values.get('--repo');
const worktreeInput = values.get('--path');
if (!path.isAbsolute(repoInput)) fail('--repo must be an absolute path. Expand ~ before invoking this script.');
if (!path.isAbsolute(worktreeInput)) fail('--path must be an absolute path. Expand ~ before invoking this script.');
const repo = path.resolve(repoInput);
let worktree = path.resolve(worktreeInput);
const branch = values.get('--branch');
const name = values.get('--name');
const base = values.get('--base') ?? 'HEAD';
if (!branch.trim()) fail('--branch must not be empty.');
if (!name.trim()) fail('--name must not be empty.');
if (repo === worktree || worktree.startsWith(`${repo}${path.sep}`)) {
  fail('The worktree path must be outside the main repository directory.');
}
if (!fs.statSync(repo, { throwIfNoEntry: false })?.isDirectory()) fail(`Repository directory does not exist: ${repo}`);
if (fs.existsSync(worktree)) fail(`Worktree destination already exists; refusing to overwrite: ${worktree}`);

const repoRoot = run('git', ['-C', repo, 'rev-parse', '--show-toplevel']);
const root = fs.realpathSync(path.resolve(repoRoot));
if (worktree === root || worktree.startsWith(`${root}${path.sep}`)) {
  fail('The worktree path must be outside the main repository directory.');
}
run('git', ['-C', root, 'check-ref-format', '--branch', branch]);

const commands = parseJson(run('herdr-app', ['commands']), 'herdr-app commands');
if (!Array.isArray(commands) || !commands.some((command) => command?.name === 'space.new')) {
  fail('The installed herdr-app CLI does not expose space.new; no worktree was created.', 1);
}
const initialSpaces = parseJson(run('herdr-app', ['ls']), 'herdr-app ls');
if (!Array.isArray(initialSpaces?.spaces)) fail('herdr-app ls returned no spaces list; no worktree was created.', 1);
const existingSpace = initialSpaces.spaces.find((space) => space?.folder && path.resolve(space.folder) === worktree);
if (existingSpace) fail(`A Herdr space already uses the destination path: ${existingSpace.name ?? existingSpace.id}`);

const parent = path.dirname(worktree);
fs.mkdirSync(parent, { recursive: true });
const realParent = fs.realpathSync(parent);
worktree = path.join(realParent, path.basename(worktree));
if (worktree === root || worktree.startsWith(`${root}${path.sep}`)) {
  fail('The worktree path must be outside the main repository directory.');
}
if (fs.existsSync(worktree)) fail(`Worktree destination already exists; refusing to overwrite: ${worktree}`);
const canonicalExistingSpace = initialSpaces.spaces.find((space) =>
  space?.folder && path.resolve(space.folder) === worktree);
if (canonicalExistingSpace) {
  fail(`A Herdr space already uses the destination path: ${canonicalExistingSpace.name ?? canonicalExistingSpace.id}`);
}
const branchExists = hasLocalBranch(root, branch);
if (!branchExists) run('git', ['-C', root, 'rev-parse', '--verify', '--end-of-options', `${base}^{commit}`]);
if (branchExists) {
  run('git', ['-C', root, 'worktree', 'add', worktree, branch]);
} else {
  run('git', ['-C', root, 'worktree', 'add', '-b', branch, worktree, base]);
}

const spaceArgs = ['do', 'space.new', '--name', name, '--folder', worktree];
if (noFocus) spaceArgs.push('--focus', 'false');
run('herdr-app', spaceArgs, {
  failureContext: `The Git worktree remains at ${worktree}; the Herdr space was not confirmed.`,
});

const finalSpaces = parseJson(run('herdr-app', ['ls'], {
  failureContext: `The Git worktree remains at ${worktree}; verify the Herdr space manually.`,
}), 'herdr-app ls');
const createdSpace = finalSpaces?.spaces?.find((space) =>
  space?.folder && path.resolve(space.folder) === worktree && space.name === name);
if (!createdSpace) {
  fail(`The Git worktree was created at ${worktree}, but herdr-app ls did not confirm a space named "${name}" at that path.`, 1);
}

process.stdout.write(`${JSON.stringify({
  repository: root,
  branch,
  worktree,
  space: { id: createdSpace.id, name: createdSpace.name, folder: createdSpace.folder },
}, null, 2)}\n`);
