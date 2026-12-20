<script setup>
import {
  CheckCircle2,
  Database,
  Eye,
  EyeOff,
  LogIn,
  LogOut,
  ShieldCheck,
  X,
} from 'lucide-vue-next'
import { ref, watch, watchEffect } from 'vue'

import brandLogo from '../assets/jianxi-logo.png'
import { usePlatform } from '../stores/platform'

const platform = usePlatform()
const dialog = ref(null)
const showPassword = ref(false)

watchEffect(() => {
  if (platform.authPanelOpen) dialog.value?.showModal()
  else dialog.value?.close()
}, { flush: 'post' })

watch([() => platform.authPanelOpen, () => platform.authMode, () => platform.auth.authenticated], () => {
  showPassword.value = false
})

function selectMode(mode) {
  if (mode === platform.authMode) return
  platform.authMode = mode
  platform.authMessage = ''
  platform.resetAuthForm(true)
}
</script>

<template>
  <dialog ref="dialog" class="account-dialog" aria-labelledby="account-dialog-title"
    @cancel.prevent="platform.closeAuthPanel()" @click.self="platform.closeAuthPanel()">
    <section v-if="platform.authPanelOpen" class="account-body">
      <header class="account-heading">
        <div class="account-title">
          <span v-if="platform.auth.authenticated" class="account-mark"><ShieldCheck :size="23" /></span>
          <img v-else class="account-mark" :src="brandLogo" alt="" />
          <div>
            <h2 id="account-dialog-title">{{ platform.auth.authenticated ? '当前身份' : platform.authMode === 'login' ? '登录职途智诊' : '注册职途智诊' }}</h2>
            <p v-if="!platform.auth.authenticated">保存求职对话，随时接着聊。</p>
          </div>
        </div>
        <button type="button" class="account-close" @click="platform.closeAuthPanel()" aria-label="关闭账号面板"
          :autofocus="platform.auth.authenticated">
          <X :size="18" />
        </button>
      </header>

      <p v-if="platform.authMessage" class="account-message" role="status">{{ platform.authMessage }}</p>

      <form v-if="!platform.auth.authenticated" class="auth-form" @submit.prevent="platform.submitAuth">
        <div v-if="platform.allowRegister" class="account-modes" role="group" aria-label="账号操作">
          <button type="button" :aria-pressed="platform.authMode === 'login'" :disabled="platform.authLoading"
            @click="selectMode('login')">登录账号</button>
          <button type="button" :aria-pressed="platform.authMode === 'register'" :disabled="platform.authLoading"
            @click="selectMode('register')">注册账号</button>
        </div>
        <label class="field">
          <span>用户名</span>
          <input v-model.trim="platform.authForm.username" autocomplete="username" autofocus required
            :placeholder="platform.authMode === 'login' ? '输入用户名' : '3–30 位字母、数字、下划线或短横线'" />
        </label>
        <label v-if="platform.authMode === 'register'" class="field">
          <span>昵称</span>
          <input v-model.trim="platform.authForm.displayName" autocomplete="nickname" placeholder="用于页面显示，可不填" />
        </label>
        <div class="field">
          <label for="account-password">密码</label>
          <div class="account-password">
            <input id="account-password" v-model="platform.authForm.password" required
              :autocomplete="platform.authMode === 'login' ? 'current-password' : 'new-password'"
              :type="showPassword ? 'text' : 'password'" :placeholder="platform.authMode === 'login' ? '输入密码' : '至少 8 位，包含字母和数字'" />
            <button type="button" :aria-label="showPassword ? '隐藏密码' : '显示密码'" @click="showPassword = !showPassword">
              <EyeOff v-if="showPassword" :size="18" /><Eye v-else :size="18" />
            </button>
          </div>
        </div>
        <div v-if="platform.authMode === 'register'" class="password-strength">
          <div class="strength-row">
            <span>密码强度</span>
            <strong :class="platform.passwordStrength.key">{{ platform.passwordStrength.label }}</strong>
          </div>
          <div class="strength-meter"><span :class="platform.passwordStrength.key"></span></div>
          <div class="check-grid">
            <span v-for="item in platform.passwordChecks" :key="item.label" :class="{ ok: item.ok }">
              <CheckCircle2 :size="14" />{{ item.label }}
            </span>
          </div>
        </div>
        <label v-if="platform.authMode === 'register'" class="field">
          <span>确认密码</span>
          <input v-model="platform.authForm.confirmPassword" autocomplete="new-password" type="password" placeholder="再次输入密码" required />
        </label>
        <button class="primary-action" type="submit" :disabled="platform.authLoading">
          <LogIn :size="17" />
          {{ platform.authLoading ? '处理中' : platform.authMode === 'login' ? '登录' : '注册并登录' }}
        </button>
      </form>

      <template v-else>
        <div class="account-profile">
          <div class="avatar" aria-hidden="true">{{ platform.currentIdentityLabel.slice(0, 1) }}</div>
          <div class="account-profile-name">
            <strong>{{ platform.currentIdentityLabel }}</strong>
            <span>{{ platform.auth.user?.username }}</span>
          </div>
          <span class="account-role">{{ platform.isAdmin ? '管理员' : platform.roleLabel(platform.auth.user?.role) }}</span>
        </div>
        <footer class="account-actions">
          <button
            v-if="platform.auth.guest_history_count"
            class="secondary-action"
            type="button"
            :disabled="platform.authLoading"
            @click="platform.importGuestRecords"
          >
            <Database :size="16" />导入 {{ platform.auth.guest_history_count }} 条访客记录
          </button>
          <button class="secondary-action account-logout" type="button" :disabled="platform.authLoading" @click="platform.logout">
            <LogOut :size="16" />退出登录
          </button>
        </footer>
      </template>
    </section>
  </dialog>
</template>

<style scoped>
.account-dialog {
  width: min(438px, calc(100% - 28px)); max-height: calc(100dvh - 28px); margin: auto; padding: 0;
  overflow: auto; border: 1px solid var(--line); border-radius: 20px; background: var(--surface);
  color: var(--ink); box-shadow: 0 26px 70px #142c4a42;
}
.account-dialog::backdrop { background: #14284371; backdrop-filter: blur(3px); }
.account-body { display: grid; gap: 20px; padding: clamp(16px, 5vw, 26px); }
.account-heading, .account-title { display: flex; align-items: center; gap: 12px; }
.account-heading { justify-content: space-between; align-items: flex-start; }
.account-mark { flex: 0 0 44px; width: 44px; height: 44px; border-radius: 12px; background: var(--primary-soft); color: var(--primary); display: grid; place-items: center; }
.account-heading h2 { margin: 0; font-size: 21px; line-height: 1.35; }
.account-heading p { margin: 4px 0 0; color: var(--muted); font-size: 13px; }
.account-close, .account-password button {
  flex: 0 0 auto; display: grid; place-items: center; width: 36px; height: 36px; padding: 0;
  border: 1px solid transparent; border-radius: 9px; color: var(--muted); background: transparent;
}
.account-close:hover, .account-password button:hover { background: var(--surface-soft); }
.auth-form { gap: 13px; }
.account-modes { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; padding: 4px; border-radius: 11px; background: var(--surface-soft); }
.account-modes button {
  min-height: 36px; border: 1px solid transparent; border-radius: 8px;
  background: transparent; color: var(--muted); font-weight: 650;
}
.account-modes button[aria-pressed="true"] { border-color: var(--line); background: var(--surface); color: var(--primary-dark); }
.auth-form .field > :is(span, label) { color: var(--ink); font-size: 13px; font-weight: 700; }
.auth-form input { width: 100%; min-height: 42px; }
.account-password { position: relative; }
.account-password input { padding-inline-end: 44px; }
.account-password button { position: absolute; inset-inline-end: 4px; inset-block-start: 3px; }
.account-profile {
  display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 12px;
  border: 1px solid var(--line); border-radius: 13px; padding: 14px; background: var(--surface-soft);
}
.account-profile-name { display: grid; gap: 3px; overflow-wrap: anywhere; }
.account-profile-name span, .account-role { color: var(--muted); font-size: 13px; }
.account-role { justify-self: end; border-radius: 20px; padding: 3px 9px; background: var(--primary-soft); color: var(--primary-dark); }
.account-actions { display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; }
.account-actions .account-logout { color: var(--danger); }
@media (max-width: 360px) {
  .account-profile { grid-template-columns: auto minmax(0, 1fr); }
  .account-role { grid-column: 2; justify-self: start; }
}
</style>
