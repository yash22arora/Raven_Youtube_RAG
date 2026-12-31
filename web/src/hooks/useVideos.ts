import { useQuery } from '@tanstack/react-query'
import { fetchVideo, fetchVideos } from '@/api/client'

export const useVideos = () => useQuery({ queryKey: ['videos'], queryFn: fetchVideos })
export const useVideo = (id: string | undefined) =>
  useQuery({ queryKey: ['video', id], queryFn: () => fetchVideo(id!), enabled: !!id })
