import { defineConfig } from 'eslint/config'
import { version as reactVersion } from 'react'
import tseslint from '@electron-toolkit/eslint-config-ts'
import eslintConfigPrettier from '@electron-toolkit/eslint-config-prettier'
import eslintPluginReact from 'eslint-plugin-react'
import eslintPluginReactHooks from 'eslint-plugin-react-hooks'
import eslintPluginReactRefresh from 'eslint-plugin-react-refresh'

export default defineConfig(
  { ignores: ['**/node_modules', '**/dist', '**/out', 'test-results'] },
  tseslint.configs.recommended,
  eslintPluginReact.configs.flat.recommended,
  eslintPluginReact.configs.flat['jsx-runtime'],
  {
    settings: {
      react: {
        // Not 'detect': in eslint-plugin-react 7.37 that calls an API ESLint 10 removed.
        version: reactVersion
      }
    }
  },
  {
    files: ['**/*.{ts,tsx}'],
    plugins: {
      'react-hooks': eslintPluginReactHooks,
      'react-refresh': eslintPluginReactRefresh
    },
    rules: {
      ...eslintPluginReactHooks.configs.recommended.rules,
      ...eslintPluginReactRefresh.configs.vite.rules
    }
  },
  {
    // Explicit return types are a style choice, not a correctness check. In the
    // renderer, components return JSX and hooks return large inferred objects,
    // so annotating them adds noise without catching anything `tsc` doesn't.
    // Plain JS files (scripts/, e2e/) can't carry type annotations at all.
    // The main process and preload keep the rule: their functions form the IPC
    // surface, where a declared return type documents the contract.
    files: ['src/renderer/**/*.{ts,tsx}', '**/*.{js,mjs,cjs}', '**/*.test.ts'],
    rules: {
      '@typescript-eslint/explicit-function-return-type': 'off'
    }
  },
  eslintConfigPrettier,
  {
    // Formatting is `npm run format`'s job, not lint's. Much of the code base
    // predates the Prettier config and has never been run through it; reporting
    // hundreds of whitespace warnings here would bury real problems. Run
    // `npm run format` as a separate, formatting-only change when convenient.
    rules: {
      'prettier/prettier': 'off'
    }
  }
)
