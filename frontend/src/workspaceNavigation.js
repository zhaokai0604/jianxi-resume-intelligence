import {
  Archive, BarChart3, BriefcaseBusiness, ClipboardList, Download, FileText,
  GraduationCap, History, MessageCircle, ShieldCheck, UploadCloud, UsersRound,
} from 'lucide-vue-next'

export const workspaceGroups = [
  {
    id: 'career', label: '求职与简历', entries: [
      { route: 'workspace-resumes', label: '简历空间', description: '查看简历、诊断和历史版本', icon: History, related: ['workspace-resume-detail'] },
      { route: 'workspace-jobs', label: '岗位库', description: '查岗位要求、招聘来源和岗位模板', icon: BriefcaseBusiness },
      { route: 'workspace-interview', label: '面试训练', description: '基于目标岗位练习面试题', icon: MessageCircle },
    ],
  },
  {
    id: 'analysis', label: '分析与结果', entries: [
      { route: 'workspace-analyze', label: '单份分析', description: '上传一份简历并生成诊断', icon: UploadCloud },
      { route: 'workspace-batch', label: '批量分析', description: '批量提交简历并查看分析', icon: Archive },
      { route: 'workspace-tasks', label: '任务中心', description: '跟进分析进度和失败任务', icon: ClipboardList },
      { route: 'workspace-reports', label: '报告中心', description: '查看和下载诊断报告', icon: Download },
      { route: 'dashboard', label: '数据概览', description: '查看个人简历和分析统计', icon: BarChart3 },
    ],
  },
  {
    id: 'teacher', label: '教师指导', role: 'teacher', entries: [
      { route: 'teacher-dashboard', label: '数据看板', icon: BarChart3 },
      { route: 'teacher-classes', label: '班级分析', icon: GraduationCap },
      { route: 'teacher-records', label: '学生概览', icon: UsersRound },
    ],
  },
  {
    id: 'admin', label: '管理后台', role: 'admin', entries: [
      { route: 'admin-users', label: '用户管理', icon: UsersRound },
      { route: 'admin-jobs', label: '岗位模板', icon: FileText },
      { route: 'admin-system', label: '系统管理', icon: ShieldCheck },
    ],
  },
]

export function visibleWorkspaceGroups(platform) {
  return workspaceGroups.filter((group) => (
    !group.role || (group.role === 'admin' ? platform.isAdmin : platform.isTeacherOrAdmin)
  ))
}

export function isWorkspaceEntryActive(entry, routeName) {
  return entry.route === routeName || Boolean(entry.related?.includes(routeName))
}
