using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Linq;

internal static partial class FrameCheck {
    static object Format() {
        var codes=new string[] {
            "unused", "account_logger_ready","sync_core_variant_raw","updating_before_ui_debounce","network_for_pill","published_badge",
            "poll_queued","poll_answered","chat_list_updating","account_network","chain_start","path","milestone","is_updating","list_catching_up",
            "poll_cycle_end","channel_resets_done","pending_outgoing_cap255","request_send_text","text_ack","outbound_success","outbound_failure","group_success",
            "launch_crash_listener_installed","window_construction","app_start","sign_in_visible","account_surface","main_surface","saving","saved",
            "pointer_kind","keyboard_activity_per_second","sign_in_stage","request_chat_history","history_answer","project_start","project_end","main_apply_start","main_apply_end",
            "rpc_subscribe","rpc_ok","rpc_failure","rpc_ack","rpc_gate","rpc_error_policy","drop_connection_status","parse_begin","parse_done","cancel_projection",
            "step_applied","page_loaded","page_detach","transition_begin","transition_end","list_publish_begin","list_publish_end","scroll_top","player_command",
            "launch_batch_request","launch_batch_ok","launch_batch_failure","begin_sending_cap255","send_ready","upload_begin","channel_reset_count_cap255","apply_difference_start"
        };
        return new {
            version=6,
            format="One JSON record per line in timeline.ndjson. All time offsets are relative to the start in start.json. Negative unavailable values are not zeros. QPC uses monotonic elapsed time. The two clocks are paired at events 240 and in screens. Some events arrive after the packet that covers their time.",
            units="t in ms, app and presents in us. Codes 32 are quantized activity seconds. Application operation numbers are fresh counters, not protocol IDs. Network events cover the instrumented requests, not all sockets. Multiple account events may overlap.",
            scope="Only the started child. Desktop timing is global. Idle gaps between presents are not evidence of dropped frames. WM_NULL is a responsiveness probe, not end-to-end input latency.",
            app=new[]{"us","code","value","operation"},
            eventNames=codes,
            technicalEvents=new[]{"240 elapsed_wall_us and batch_sequence","241 rows_lost_in_client","242 previous_write_us"},
            status=new[]{"online","waiting","connecting","updating"},
            chain=new[]{"launch","session_reset","gap","restart"},
            path=new[]{"old","core","one"},
            milestones=new[]{"postboxOpened","networkCreated","primaryReady","accountsPublished","masterAlways","masterClient","connectionResumed","connected","titleCleared","idle"},
            accountSurface=new[]{"signed_out","signed_in","restricted"},
            signIn=new[]{"none","refresh_qr","request_code","submit_code","submit_password","cancel","passkey","request_code_failure","proxy"},
            pointer=new[]{"none","primary_down","primary_up","other_down","other_up","drag","move","scroll","gesture"},
            historyStep="bit 0 last, bit 1 unchanged",
            player=new[]{"none","play","pause","toggle","seek","seek_with_play","rate"},
            rpc=new[]{"other","state","difference","channel_difference","dialogs","history","send","media_or_forward","filters_or_topics","search","typing_or_read","edit_or_react","upload","file","auth","help","account","messages","channels","people","stories","call"},
            failureGroup=new[]{"other","303","400","401","403","404","406","420","5xx","negative"},
            policy=new[]{"other","flood_wait","server_error"},
            pings=new[]{"ms","visible","foreground","client_w","client_h","wm_null_us","error","maximized","move_or_resize","late_ms","probe_start_us","ui_slot","largest_is_foreground"},
            gauges=new[]{"ms","period_ms","app_cpu_permille","working_mib","private_mib","read_count","write_count","other_count","read_bytes","write_bytes","other_bytes",
                "gpu_max_engine_permille","gpu_3d_permille","gpu_dedicated_mb","gpu_shared_mb","system_cpu_permille","free_ram_mib","page_fault_count","peak_working_mib","commit_mib","peak_commit_mib","ui_slot","sampling_ms","crash_receiver_attached","virtual_mib","peak_virtual_mib","paged_pool_kib","nonpaged_pool_kib","peak_paged_pool_kib","peak_nonpaged_pool_kib"},
            minuteMin=new[]{"first_ms","last_ms","samples","working_mib","private_mib","virtual_mib","threads","handles","gdi","user_objects","gpu_dedicated_mib","gpu_shared_mib","recorder_mib"},
            memoryNotes="Individual minima by elapsed minute. Partial first and last windows and gaps are possible. Negative values are unavailable. Virtual size includes reservations. An increase alone does not establish a leak.",
            screens=new[]{"ms","wall_delta_ms","awake_delta_ms","ac","battery_flags","charge_pct","saver","monitors","primary_w","primary_h","screen_w","screen_h","work_w","work_h","x_relative_to_screen","y_relative_to_screen","frame_w","frame_h","dpi","physical_mib","available_mib","commit_limit_mib","commit_spare_mib","network_available","remote_desktop","system_drive_free_mib"},
            threads=new[]{"ms","reason","slot","ui","thread_state","wait_reason","kernel_us","user_us"},
            threadReasons=new[]{"periodic","slow","blocked","manual_marker"},
            threadState="System.Diagnostics.ThreadState and ThreadWaitReason. Slot replaces the OS identifier and can be reused after a thread exits.",
            driver="timestamps (ms) of Windows display event 4101 only",
            clock=new[]{"ms","probe_gap_ms","late_ms","wall_delta_ms","awake_delta_ms"},
            stages=new[]{"begin_us","end_us","outer_stage","frame_us","draw_us","tiles_us","encode_us","acquire_us","submit_us","present_us","width","height","regions","bounds_pixels","region_pixels","paint_mode","quads","quads_after_filter","custom_layers","presents","present_dirty_rects","result","flags","compute_damage_us","present_enter_us","present_return_us","tile_activities","max_depth","pre_draw_us","sequence","reserved"},
            stageNames=new[]{"frame","draw","tiles","encode","acquire","submit","present","standalone_event"},
            stageNotes="Exclusive CPU-side stage wall times, not GPU execution. pre_draw and damage overlap their parent. A top-level stage need not present. For multiple presents in one stage the last call supplies its result and timestamps.",
            paintModes=new[]{"no_d3d_region","empty_damage","full","one","sparse"},
            stageFlags="1 skipped draw, 2 held frame, 4 reset damage tracking, 8 handling device loss, 16 resize request, 64 software, 256 depth exceeded",
            presents=new[]{"enter_us","return_us","chain","result","flags","sync_interval"},
            dumps=new[]{"ms","kind","result","cost_ms","bytes","exception_code","module_index","relative_offset"},
            dumpKinds=new[]{"watcher_error","hang_3s","hang_7s","unhandled_exception","manual"},
            dumpResult="0 success. -2 exited, -3 no frame, -4 quota, -5 low disk, -6 folder, -7..-11 local fault. Other values are system errors. Raw dump files stay local.",
            windows=new {markerMs="foreground Ctrl+Shift+9",windowChanges="see end.json windows changeFields", details="see end.json windows detailFields",desktopWide="see end.json windows desktopFields"}
        };
    }
    static string Summary(Archive a, StateSamples s, long now, int? exit, bool dxgi, int lost, bool partial, bool trial, int waiting, int appErrors, bool notice, int dumpCount,int dumpErrors,Stages stages) {
        var b=new StringBuilder();
        b.AppendLine("Telegram на Windows   ·   "+BuildLabel);
        b.AppendLine((trial?"Проверка без входа":"Тестовый клиент")+"   ·   "+TimeSpan.FromMilliseconds(now).ToString("c"));
        b.AppendLine("Выход из процесса    "+(exit.HasValue?("0x"+unchecked((uint)exit.Value).ToString("X8")):"нет подтверждения"));
        if(partial) b.AppendLine("В записи есть пропуски. Подробности в end.json.");
        b.AppendLine();
        b.AppendLine("События внутри клиента    "+a.Events);
        b.AppendLine("Запросы приложения    "+a.Frequencies[40]+"    Ответы    "+a.Frequencies[41]+"    Ошибки    "+a.Frequencies[42]);
        b.AppendLine("Запросы отправки текста    "+a.Frequencies[18]+"    Ранние подтверждения    "+a.Frequencies[19]);
        b.AppendLine("Ответы истории    "+a.Frequencies[35]+"    Проекции списка сообщений    "+a.Frequencies[37]);
        b.AppendLine("Опросы синхронизации    "+a.Frequencies[6]+"    Ответы    "+a.Frequencies[7]);
        if(a.Frequencies[5]==0) b.AppendLine("Статус Updating    нет данных");
        else if(!a.Continuous(now) || waiting!=0) b.AppendLine("Статус Updating    в данных есть разрывы. Нужен разбор отдельных интервалов.");
        else {
            b.AppendLine("Статус Updating    "+(a.Updating()/1000000.0).ToString("F1")+" с    Самый долгий отрезок    "+(a.LongestUpdating()/1000000.0).ToString("F1")+" с");
            if(a.ActiveSince>=0) b.AppendLine("Конец последнего отрезка неизвестен. Учтено время до последней метки клиента.");
            b.AppendLine("Запросы отправки текста во время Updating    "+a.SentDuringUpdate+"    Успешные ответы за это время    "+a.AnsweredDuringUpdate);
            b.AppendLine("Учтены события всех аккаунтов. Видимость надписи на экране не измеряется.");
        }
        b.AppendLine("Первое видимое окно    "+(s.firstVisible<0?"нет данных":s.firstVisible+" мс"));
        b.AppendLine("Проверки отклика    "+s.pingCount+"    Ответ дольше 50 мс    "+s.slow+"    Тайм-ауты    "+s.timeoutCount);
        b.AppendLine("Максимум среди успешных ответов    "+(s.successful==0?"нет данных":(s.peakPing/1000.0).ToString("F1")+" мс"));
        b.AppendLine("Вызовы Present    "+(dxgi?s.frames.ToString():"счётчик недоступен")+"    Ошибки DXGI    "+(dxgi?s.presentErrors.ToString():"—"));
        b.AppendLine("Встроенный Present    "+(stages.Connected?stages.Calls.ToString():"нет данных")+"    Отрисовки нескольких областей за раз    "+stages.Multi);
        b.AppendLine("Замеры GPU    "+s.gpu+" из "+s.gaugesTaken+"    Пик рабочей памяти    "+s.peakMemory+" МиБ");
        s.resources.Describe(b);
        b.AppendLine("Отметки вручную    "+s.marks+"    Дампы    "+dumpCount+"    Не записалось    "+dumpErrors);
        b.AppendLine("Обработчик вылета подключился    "+(notice?"да":"нет"));
        b.AppendLine("Потери ETW    "+(lost>=0?lost.ToString():"нет данных")+"    Пропущено клиентом    "+a.CoreSkips);
        b.AppendLine("Пропущено пакетов    "+a.LostPackets+"    Незавершённых файлов    "+waiting+"    Ошибок записи    "+(a.WriteErrors+appErrors));
        b.AppendLine();
        b.AppendLine("Числа запросов и ответов могут различаться при отмене операции или выходе из приложения. Это счётчики диагностических событий.");
        b.AppendLine("Отклик окна измерен служебным сообщением Windows. В паузах приложение может не рисовать новые кадры. Сводка сама по себе не доказывает потерю кадров.");
        b.AppendLine("В архиве есть техническая история сеанса и характеристики компьютера. Файлы .dmp остаются отдельно на этом ПК.");
        return b.ToString();
    }
}