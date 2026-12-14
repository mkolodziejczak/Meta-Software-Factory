# Dependency updates

How this factory changes the project's dependencies, whatever the work.

1. **The project's own tool, always.** Add, remove and update dependencies with the package tool
   the project uses (npm, pnpm, yarn, uv, pip, go, cargo, dart or flutter pub, dotnet, composer,
   Maven, Gradle), so the lockfile is regenerated and stays consistent. Never hand-edit a lockfile.
2. **Small, separable steps.** Security fixes first, then patch and minor updates of one ecosystem
   together, then each major version on its own. One concern per change, so a failure points at
   its cause and can be reverted alone.
3. **Read before a major.** Read the changelog and the migration guide of every major update and
   check the code for each breaking change before bumping. Record the breaking changes you handled.
4. **Green before and after.** The build and the tests are as green after an update as before it.
   Never weaken, skip or delete a test to make an update pass, and never pin a package back
   silently: a package held back gets its reason written down.
5. **Revert cleanly.** An update that cannot be made safe is undone completely: manifest and
   lockfiles back as they were, installed packages back in line with the lockfile.
6. **Respect the policy.** `knowledge/dependency_updates.json` lists the packages this project
   never updates (and those whose majors are held back), whether majors are allowed and how much
   one run does. A known vulnerability is fixed even when majors are off, as its own change.
