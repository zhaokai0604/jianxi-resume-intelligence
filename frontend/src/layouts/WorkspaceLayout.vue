<script setup>
import { ArrowLeft, Menu, Settings, Sparkles, UserRound, X } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import { usePlatform } from '../stores/platform'
import brandLogo from '../assets/jianxi-logo.png'
import beianBadge from '../assets/beian-badge.png'
import { isWorkspaceEntryActive, visibleWorkspaceGroups } from '../workspaceNavigation'

const platform = usePlatform()
const route = useRoute()
const sidebarOpen = ref(false)

const showTopbar = computed(() => !['dashboard', 'login', 'register'].includes(route.name))
const showHomeFooter = computed(() => route.name === 'dashboard')
const groups = computed(() => visibleWorkspaceGroups(platform))

function closeSidebar() {
  sidebarOpen.value = false
}

watch(
  () => route.fullPath,
  () => closeSidebar(),
)
</script>

<template>
  <main class="app-shell" :class="{ 'sidebar-open': sidebarOpen }" @keydown.esc="closeSidebar">
    <button type="button" class="mobile-nav-toggle" aria-label="打开导航菜单" aria-controls="platform-sidebar"
      :aria-expanded="sidebarOpen" @click="sidebarOpen = true">
      <Menu :size="22" />
    </button>
    <div class="sidebar-backdrop" aria-hidden="true" @click="closeSidebar" />

    <aside id="platform-sidebar" class="app-sidebar" aria-label="平台导航">
      <div class="sidebar-inner">
        <div class="brand brand-block">
          <div class="brand-mark">
            <img :src="brandLogo" alt="" />
          </div>
          <div>
            <h1>职途智诊</h1>
            <p>就业指导工作台</p>
          </div>
          <button type="button" class="sidebar-close" aria-label="关闭导航" @click="closeSidebar">
            <X :size="20" />
          </button>
        </div>

        <RouterLink class="workspace-home-link" :to="{ name: 'employment' }">
          <Sparkles :size="17" />返回就业对话
        </RouterLink>
        <nav class="sidebar-scroll workspace-nav" aria-label="平台功能">
          <details v-for="group in groups" :key="group.id" class="sidebar-panel"
            :open="group.entries.some((entry) => isWorkspaceEntryActive(entry, route.name))">
            <summary class="sidebar-label">{{ group.label }}</summary>
            <div class="side-nav">
              <RouterLink v-for="entry in group.entries" :key="entry.route" :to="{ name: entry.route }"
                :class="{ active: isWorkspaceEntryActive(entry, route.name) }">
                <component :is="entry.icon" :size="17" />{{ entry.label }}
              </RouterLink>
            </div>
          </details>
        </nav>

        <section class="sidebar-status">
          <div class="workspace-account-actions">
            <button type="button" class="workspace-account" @click="platform.openAuthPanel('login', false)">
              <UserRound :size="17" />{{ platform.auth.authenticated ? platform.currentIdentityLabel : '登录 / 注册' }}
            </button>
            <button type="button" class="workspace-settings" aria-label="设置" @click="platform.openSettingsPanel">
              <Settings :size="17" />
            </button>
          </div>
        </section>
      </div>
    </aside>

    <section class="app-main">
      <header v-if="showTopbar" class="workspace-topbar">
        <div class="workspace-topbar-copy">
          <div class="breadcrumb">{{ platform.breadcrumbLabel }}</div>
          <h2>{{ platform.pageTitle }}</h2>
          <p v-if="platform.pageSubtitle">{{ platform.pageSubtitle }}</p>
        </div>
        <button
          v-if="platform.showBackButton"
          type="button"
          class="topbar-back-button"
          aria-label="返回上一页"
          @click="platform.goBack"
        >
          <ArrowLeft :size="17" />
          <span>返回</span>
        </button>
      </header>

      <section class="workspace" :class="{ 'workspace--dashboard': route.name === 'dashboard' || route.name === 'login' || route.name === 'register' }">
        <div v-if="platform.error" class="alert alert-dismissible" role="alert">
          <span>{{ platform.error }}</span>
          <button type="button" class="alert-close" aria-label="关闭提示" @click="platform.clearError">
            <X :size="16" />
          </button>
        </div>
        <router-view v-slot="{ Component }">
          <Transition name="page-fade" mode="out-in">
            <component :is="Component" />
          </Transition>
        </router-view>
      </section>
      <footer v-if="showHomeFooter" class="site-footer" aria-label="备案信息">
        <div class="site-footer-inner">
          <span>
            工信部备案号：
            <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">
              陕ICP备2026002284号-3
            </a>
          </span>
          <span class="public-security-record">
            <img :src="beianBadge" alt="" aria-hidden="true" />
            <span>公安备案号：陕公网安备61012402000330号</span>
          </span>
        </div>
      </footer>
    </section>
  </main>
</template>
