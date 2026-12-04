import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import StartupVoucherView from '@/views/StartupVoucherView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/startup-voucher', name: 'startup-voucher', component: StartupVoucherView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
